"""
The chat target for a registered `anthropic` provider: request building, headers, error mapping and response translation.

`AnthropicTarget` plugs into `routing.TARGET_FACTORIES`, so the inference engine never branches on a provider kind. It builds
the body with `to_anthropic_request`, sends the server-held key, and turns Anthropic's event stream or blocking body into
OpenAI chunks with `anthropic_stream`. Failures are fixed readable sentences from `anthropic_errors`.

Signed thinking blocks: assistant messages may carry `anthropic_thinking`. `prepare` keeps them only inside the open tool
loop (after the last user message that does not follow a tool message); earlier turns are the ones compaction, edits and
model switches change, and Anthropic needs the blocks only for the loop in progress. A 400 that says the thinking
`signature` is invalid means earlier history changed: the first one is retried once with every block removed, a second one
fails with a fixed sentence.

The stored address is the host (for example `https://api.anthropic.com`); a trailing `/v1` is tolerated and never doubled.
"""
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Dict, List, Optional

import httpx

from backend import config
from backend.error_handling import ProviderError
from backend.providers import anthropic_errors, anthropic_stream, routing
from backend.providers.anthropic_request import AnthropicRequestError, to_anthropic_request

ANTHROPIC_API_VERSION = "2023-06-01"  # a protocol constant: the `anthropic-version` header value
MESSAGES_PATH = "/v1/messages"
THINKING_KEY = "anthropic_thinking"


def api_root(base_url: str) -> str:
    """The address without trailing slashes and without one trailing `/v1`."""
    root = base_url.strip().rstrip("/")
    if root.endswith("/v1"):
        root = root[: -len("/v1")]
    return root.rstrip("/")


def request_headers(key: Optional[str]) -> Dict[str, str]:
    """The required Anthropic headers (the key goes in `x-api-key`)."""
    headers = {"anthropic-version": ANTHROPIC_API_VERSION, "content-type": "application/json"}
    if key:
        headers["x-api-key"] = key
    return headers


def _loop_start(messages: List[dict]) -> int:
    """Index of the first message of the open tool loop: the last user message whose predecessor is not a tool message."""
    start = -1
    for i, message in enumerate(messages):
        if message.get("role") == "user" and (i == 0 or messages[i - 1].get("role") != "tool"):
            start = i
    return start


def strip_thinking(messages: List[dict], keep_after: Optional[int]) -> List[dict]:
    """
    Copies of `messages` without `anthropic_thinking` except on assistant messages after index `keep_after`
    (`None` drops it everywhere). The input is not modified.
    """
    result = []
    for i, message in enumerate(messages):
        if isinstance(message, dict) and THINKING_KEY in message and (keep_after is None or i <= keep_after):
            message = {k: v for k, v in message.items() if k != THINKING_KEY}
        result.append(message)
    return result


@dataclass(repr=False)
class AnthropicTarget(routing.ChatTarget):
    """A direct call to the Anthropic Messages API with the server-held key."""

    provider_name: str = ""
    url: str = ""
    upstream_model: str = ""
    base_url: str = ""
    headers: Dict[str, str] = field(default_factory=dict, repr=False)
    _key: Optional[str] = field(default=None, repr=False)
    kind: str = "anthropic"
    wraps_errors: bool = True
    usage: Optional[dict] = None
    _drop_all_thinking: bool = field(default=False, repr=False)

    def __repr__(self) -> str:
        return f"AnthropicTarget(provider={self.provider_name!r}, model={self.upstream_model!r})"

    def prepare(self, payload: dict) -> dict:
        """The Anthropic body for the engine payload: upstream model, replay window applied, translated; usage reset."""
        self.usage = None  # called at the start of every engine attempt, so a failed attempt leaves no usage behind
        body = dict(payload)
        body["model"] = self.upstream_model
        messages = list(body.get("messages") or [])
        body["messages"] = strip_thinking(messages, None if self._drop_all_thinking else _loop_start(messages))
        try:
            return to_anthropic_request(body, config.ANTHROPIC_DEFAULT_MAX_TOKENS)
        except AnthropicRequestError as e:
            raise ProviderError(f"{self.provider_name}: {e}", detail="request_translation") from None

    def error_for(self, status: Optional[int], body: Any) -> ProviderError:
        """The readable error for a status and body; a thinking-signature 400 sets the strip-all flag (first) or fails (second)."""
        parsed = anthropic_errors.parse_error_payload(body)
        if parsed.message_class == anthropic_errors.CLASS_BINDING and status in (None, 400):
            if self._drop_all_thinking:
                return ProviderError(anthropic_errors.BINDING_FAILED.format(name=self.provider_name), detail=_detail(status, parsed))
            self._drop_all_thinking = True
            return ProviderError(anthropic_errors.BINDING_RETRY.format(name=self.provider_name), retryable=True,
                                 detail=_detail(status, parsed))
        return anthropic_errors.error_for_type(self.provider_name, self.upstream_model, status, parsed)

    def connection_error(self) -> ProviderError:
        """The retryable error for a failed connection."""
        return ProviderError(f"{self.provider_name} could not be reached. Check the address or try again later.", retryable=True,
                             detail="connection")

    def unreadable_error(self) -> ProviderError:
        """The non-retryable error for a reply that is not what Anthropic sends."""
        return ProviderError(f"{self.provider_name} sent a reply that could not be read. Ask an admin to check the provider address.",
                             detail="unreadable_body")

    async def lines(self, response: httpx.Response) -> AsyncIterator[str]:
        """The OpenAI SSE lines of a streaming response; a stream without `message_stop` raises a retryable error."""
        translator = anthropic_stream.StreamTranslator(self.provider_name, self.upstream_model)  # fresh state for every attempt
        self.usage = None
        seen_data = False
        async for line in response.aiter_lines():
            if not line.startswith("data:"):
                continue  # `event:` names, blank separators and comments
            seen_data = True
            for out in translator.feed(line[5:].strip()):
                yield out
            self.usage = dict(translator.usage) if translator.usage else None
            if translator.message_stopped:
                return
        if not seen_data:  # not an event stream at all (for example an HTML page from a wrong address): retrying cannot help
            raise self.unreadable_error()
        raise ProviderError(f"{self.provider_name}: the response was interrupted. Try again.", retryable=True,
                            detail="no_message_stop")

    def parse_json(self, data: Any) -> dict:
        """A blocking Message body as an OpenAI completion; sets `usage`."""
        completion = anthropic_stream.translate_message(data, self.provider_name, self.upstream_model)
        self.usage = completion["usage"]
        return completion


def _detail(status: Optional[int], parsed: anthropic_errors.ParsedError) -> str:
    return anthropic_errors.error_for_type("", "", status, parsed).detail


async def anthropic_factory(provider: dict, model: dict, proxy_url: str, proxy_headers: Dict[str, str]) -> AnthropicTarget:
    """The factory registered for kind `anthropic`: the SSRF check, the required key, the target."""
    await routing.check_address(provider)
    key = routing.read_provider_key(provider, required=True)
    return AnthropicTarget(provider_name=provider["name"], url=api_root(provider["base_url"]) + MESSAGES_PATH,
                           upstream_model=model["model_id"], base_url=provider["base_url"], headers=request_headers(key),
                           _key=key)
