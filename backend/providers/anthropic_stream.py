"""
Anthropic responses in the OpenAI chunk shape the agent pipeline already reads. Pure: no I/O, no SDK.

`StreamTranslator` turns the `data:` JSON of Anthropic's server-sent events into OpenAI `chat.completion.chunk` lines (text as
`content`, thinking as `reasoning_content`, tool_use blocks as `tool_calls` deltas, then one chunk with `finish_reason` and
`data: [DONE]`). `translate_message` does the same for a blocking Message body. Both validate the response with Pydantic (an
external boundary) and share one stop-reason table.

Signed thinking blocks: when a thinking block (or `redacted_thinking`) ends, one chunk with `delta.anthropic_thinking` (a list
holding the complete block) is emitted. It is opaque state for replay and never reaches the client (the chat handler stores it).

Tolerance, stated once: unknown event types, unknown block types (and their deltas) and unknown delta types are ignored, so a
new Anthropic feature never breaks a turn. Everything else that is wrong fails loudly: an unknown or missing stop reason, a
refusal, a tool call cut off by `max_tokens`, a stream that ends without `message_stop`, an unreadable event.

Usage is exposed as `translator.usage` in OpenAI form (`to_openai_usage`); it is never emitted as a chunk.
"""
import json
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ValidationError

from backend.error_handling import ProviderError
from backend.providers import anthropic_errors

STOP_TO_FINISH = {"end_turn": "stop", "stop_sequence": "stop", "tool_use": "tool_calls", "max_tokens": "length"}
_USAGE_FIELDS = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")


class _Usage(BaseModel):
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    cache_creation_input_tokens: Optional[int] = None
    cache_read_input_tokens: Optional[int] = None


class _Block(BaseModel):
    type: str = ""
    id: Optional[str] = None
    name: Optional[str] = None
    text: Optional[str] = None
    thinking: Optional[str] = None
    signature: Optional[str] = None
    data: Optional[str] = None
    input: Any = None


class _Delta(BaseModel):
    type: Optional[str] = None
    text: Optional[str] = None
    thinking: Optional[str] = None
    signature: Optional[str] = None
    partial_json: Optional[str] = None
    stop_reason: Optional[str] = None


class _Message(BaseModel):
    id: Optional[str] = None
    model: Optional[str] = None
    usage: Optional[_Usage] = None
    stop_reason: Optional[str] = None
    content: List[_Block] = []


class _Event(BaseModel):
    type: str
    index: Optional[int] = None
    message: Optional[_Message] = None
    content_block: Optional[_Block] = None
    delta: Optional[_Delta] = None
    usage: Optional[_Usage] = None
    error: Any = None


def unreadable_error(provider_name: str, cause: Optional[BaseException] = None) -> ProviderError:
    """The retryable error for a response that does not parse (only the exception's class name is kept)."""
    return ProviderError(f"{provider_name} sent a response that could not be read.", retryable=True,
                         detail=type(cause).__name__ if cause else "unreadable")


def to_openai_usage(usage: Dict[str, int]) -> Dict[str, int]:
    """
    Anthropic usage fields as OpenAI usage. `prompt_tokens` counts input plus cache creation and cache reads. The cache
    fields are kept when present, and `prompt_n` and `predicted_n` are the llama.cpp-style keys the admin log viewer reads.
    """
    prompt = sum(usage.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
    completion = usage.get("output_tokens") or 0
    result = {"prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": prompt + completion,
              "prompt_n": prompt, "predicted_n": completion}
    for key in ("cache_read_input_tokens", "cache_creation_input_tokens"):
        if usage.get(key) is not None:
            result[key] = usage[key]
    return result


def finish_reason(provider_name: str, stop_reason: Optional[str], tool_started: bool) -> str:
    """
    The OpenAI `finish_reason` for an Anthropic stop reason, or a non-retryable `ProviderError` when the turn must fail:
    a refusal, a context overflow, `max_tokens` with a tool call begun (its input is truncated and must never run), and
    `pause_turn` or any other value (fail loudly instead of guessing).
    """
    name = provider_name
    if stop_reason == "max_tokens" and tool_started:
        raise ProviderError(f"{name}: the answer was cut off before the tool call finished. Try a shorter request.",
                            detail="stop_reason=max_tokens")
    if stop_reason in STOP_TO_FINISH:
        return STOP_TO_FINISH[stop_reason]
    if stop_reason == "refusal":
        raise ProviderError(f"{name}: the model declined this request.", detail="stop_reason=refusal")
    if stop_reason == "model_context_window_exceeded":
        raise ProviderError(anthropic_errors.TOO_LONG.format(name=name), detail="stop_reason=model_context_window_exceeded")
    raise ProviderError(f"{name} ended the answer in an unexpected way.", detail=f"stop_reason={str(stop_reason)[:40]}")


class StreamTranslator:
    """
    One Anthropic response stream to OpenAI SSE lines. Create one per request attempt (it holds all state).

    `feed(data)` takes the JSON text of one `data:` line and returns the lines to emit (each `data: {...}`, the last
    being `data: [DONE]`). `usage` is the OpenAI-form usage so far (empty until the first usage arrives).
    """

    def __init__(self, provider_name: str, model: str):
        self.provider_name = provider_name
        self.model = model
        self.usage: Dict[str, int] = {}
        self.stop_reason: Optional[str] = None
        self.message_stopped = False
        self._raw_usage: Dict[str, int] = {}
        self._blocks: Dict[int, dict] = {}
        self._tool_count = 0
        self._id = "chatcmpl-anthropic"

    def _chunk(self, delta: dict, finish: Optional[str] = None) -> str:
        data = {"id": self._id, "object": "chat.completion.chunk", "model": self.model,
                "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
        return "data: " + json.dumps(data)

    def _merge_usage(self, usage: Optional[_Usage]) -> None:
        if usage is None:
            return
        for field in _USAGE_FIELDS:
            value = getattr(usage, field)
            if value is not None:
                self._raw_usage[field] = value
        self.usage = to_openai_usage(self._raw_usage)

    def feed(self, data: str) -> List[str]:
        """Translate one event; raises `ProviderError` for an error event, a bad stop reason or an unreadable event."""
        try:
            raw = json.loads(data)
            if isinstance(raw, dict) and raw.get("type") == "error":
                raise anthropic_errors.error_for_type(self.provider_name, self.model, None,
                                                      anthropic_errors.parse_error_payload(raw))
            event = _Event.model_validate(raw)
        except ProviderError:
            raise
        except (ValueError, ValidationError) as exc:
            raise unreadable_error(self.provider_name, exc) from None
        handler = getattr(self, "_on_" + event.type, None)
        return handler(event) if handler else []

    def _on_message_start(self, event: _Event) -> List[str]:
        if event.message is not None:
            if event.message.id:
                self._id = event.message.id
            self._merge_usage(event.message.usage)
        return []

    def _on_content_block_start(self, event: _Event) -> List[str]:
        block = event.content_block or _Block()
        index = event.index if event.index is not None else -1
        if block.type == "text":
            self._blocks[index] = {"kind": "text"}
            return [self._chunk({"content": block.text})] if block.text else []
        if block.type == "thinking":
            self._blocks[index] = {"kind": "thinking", "thinking": block.thinking or "", "signature": block.signature or ""}
            return [self._chunk({"reasoning_content": block.thinking})] if block.thinking else []
        if block.type == "redacted_thinking":
            self._blocks[index] = {"kind": "redacted", "data": block.data or ""}
            return []
        if block.type == "tool_use":
            position = self._tool_count
            self._tool_count += 1
            self._blocks[index] = {"kind": "tool", "position": position, "args": False}
            call = {"index": position, "id": block.id, "type": "function", "function": {"name": block.name, "arguments": ""}}
            return [self._chunk({"tool_calls": [call]})]
        return []  # an unknown block type: its deltas and stop are ignored by index

    def _on_content_block_delta(self, event: _Event) -> List[str]:
        state = self._blocks.get(event.index if event.index is not None else -1)
        delta = event.delta or _Delta()
        if state is None:
            return []
        if state["kind"] == "text" and delta.type == "text_delta" and delta.text:
            return [self._chunk({"content": delta.text})]
        if state["kind"] == "thinking":
            if delta.type == "thinking_delta" and delta.thinking:
                state["thinking"] += delta.thinking
                return [self._chunk({"reasoning_content": delta.thinking})]
            if delta.type == "signature_delta" and delta.signature:
                state["signature"] += delta.signature
            return []
        if state["kind"] == "tool" and delta.type == "input_json_delta" and delta.partial_json:
            state["args"] = True
            call = {"index": state["position"], "function": {"arguments": delta.partial_json}}
            return [self._chunk({"tool_calls": [call]})]
        return []

    def _on_content_block_stop(self, event: _Event) -> List[str]:
        state = self._blocks.pop(event.index if event.index is not None else -1, None)
        if state is None:
            return []
        if state["kind"] == "thinking":
            block = {"type": "thinking", "thinking": state["thinking"], "signature": state["signature"]}
            return [self._chunk({"anthropic_thinking": [block]})]
        if state["kind"] == "redacted":
            return [self._chunk({"anthropic_thinking": [{"type": "redacted_thinking", "data": state["data"]}]})]
        if state["kind"] == "tool" and not state["args"]:
            call = {"index": state["position"], "function": {"arguments": "{}"}}
            return [self._chunk({"tool_calls": [call]})]
        return []

    def _on_message_delta(self, event: _Event) -> List[str]:
        if event.delta is not None and event.delta.stop_reason is not None:
            self.stop_reason = event.delta.stop_reason
        self._merge_usage(event.usage)
        return []

    def _on_message_stop(self, event: _Event) -> List[str]:
        finish = finish_reason(self.provider_name, self.stop_reason, self._tool_count > 0)
        self.message_stopped = True
        return [self._chunk({}, finish), "data: [DONE]"]


def translate_message(body: Any, provider_name: str, model: str) -> dict:
    """
    A blocking Anthropic Message body as an OpenAI `chat.completion` dict (content, reasoning, tool calls, signed thinking
    blocks, finish reason and usage). A body of `type: error` raises through `anthropic_errors`.
    """
    if isinstance(body, dict) and body.get("type") == "error":
        raise anthropic_errors.error_for_type(provider_name, model, None, anthropic_errors.parse_error_payload(body))
    try:
        message = _Message.model_validate(body)
    except ValidationError as exc:
        raise unreadable_error(provider_name, exc) from None
    texts, thoughts, tool_calls, signed = [], [], [], []
    for block in message.content:
        if block.type == "text" and block.text:
            texts.append(block.text)
        elif block.type == "thinking":
            thoughts.append(block.thinking or "")
            signed.append({"type": "thinking", "thinking": block.thinking or "", "signature": block.signature or ""})
        elif block.type == "redacted_thinking":
            signed.append({"type": "redacted_thinking", "data": block.data or ""})
        elif block.type == "tool_use":
            tool_calls.append({"id": block.id, "type": "function",
                               "function": {"name": block.name, "arguments": json.dumps(block.input if block.input is not None else {})}})
    finish = finish_reason(provider_name, message.stop_reason, bool(tool_calls))
    out: Dict[str, Any] = {"role": "assistant", "content": "".join(texts)}
    if any(thoughts):
        out["reasoning_content"] = "".join(thoughts)
    if tool_calls:
        out["tool_calls"] = tool_calls
    if signed:
        out["anthropic_thinking"] = signed
    raw_usage = {f: getattr(message.usage, f) for f in _USAGE_FIELDS if message.usage and getattr(message.usage, f) is not None}
    return {"id": message.id or "chatcmpl-anthropic", "object": "chat.completion", "model": message.model or model,
            "choices": [{"index": 0, "message": out, "finish_reason": finish}], "usage": to_openai_usage(raw_usage)}
