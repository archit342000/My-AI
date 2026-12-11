"""
Where a chat's model is sent: the inference proxy (llama.cpp) or a registered provider.

`resolve_chat_target` turns the model string a chat uses into a `ChatTarget`, the small seam the inference engine calls and
nothing else, so the engine never branches on a provider kind. A registry miss, a disabled provider or model and the
`llamacpp` kind all give `ProxyTarget` with the model string unchanged (live llama.cpp models that are not in the registry
keep working by their bare id). Kind `openai` gives `OpenAITarget`. A provider kind is added by registering a factory in
`TARGET_FACTORIES`; kind `anthropic` gives `AnthropicTarget` (`anthropic_target.py`). A kind without a factory raises a
readable "not available yet" error.

Errors are `ProviderError`s with fixed sentences. A target holds the plaintext key only in a private field that `repr` hides.
"""
import json
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Awaitable, Callable, Dict, Optional

from backend.error_handling import ProviderError
from backend.providers import crypto, openai_compat, registry
from backend.providers.url_check import check_provider_url

PROXY_CHAT_PATH = "/api/models/v1/chat/completions"
KEY_UNREADABLE = "{name}: the API key is missing or cannot be read. Ask an admin to set it again."
# The administrator's page (test and refresh) says what to do instead of asking an admin.
KEY_UNREADABLE_ADMIN = "The key is missing or cannot be read. Set it again."
NOT_AVAILABLE = "{name}: this provider type is not available yet."


class ChatTarget:
    """
    What the engine needs to send one chat request. Created per call, so `usage` belongs to that call.

    `url`/`headers` are the request address and headers; `kind`/`provider_name` identify it (`provider_name` is None for the
    proxy); `wraps_errors` is True when connection failures and non-2xx statuses must become `ProviderError`s.
    """

    kind = "llamacpp"
    provider_name: Optional[str] = None
    url = ""
    headers: Dict[str, str] = {}
    upstream_model = ""
    wraps_errors = False
    usage: Optional[dict] = None

    def prepare(self, payload: dict) -> dict:
        """The body to send, from the engine's normalised payload."""
        return payload

    def error_for(self, status: Optional[int], body: Any) -> ProviderError:
        """The readable error for an error status (or an error carried in a body when `status` is None)."""
        raise NotImplementedError

    def connection_error(self) -> ProviderError:
        """The retryable error for a failed connection."""
        raise NotImplementedError

    def unreadable_error(self) -> ProviderError:
        """The error for a 200 reply whose body is not JSON."""
        raise NotImplementedError

    async def lines(self, response) -> AsyncIterator[str]:
        """The SSE lines of a streaming response, in OpenAI shape."""
        async for line in response.aiter_lines():
            yield line

    def parse_json(self, data: Any) -> Any:
        """A blocking response body in OpenAI shape."""
        return data


@dataclass(repr=False)
class ProxyTarget(ChatTarget):
    """The inference proxy: every method is the identity or today's behaviour."""

    url: str = ""
    headers: Dict[str, str] = field(default_factory=dict)
    upstream_model: str = ""
    kind: str = "llamacpp"

    def __repr__(self) -> str:
        return f"ProxyTarget(url={self.url!r})"

    def prepare(self, payload: dict) -> dict:
        """The payload with the Anthropic-only `anthropic_thinking` removed from messages, so llama.cpp never receives it."""
        messages = payload.get("messages")
        if not isinstance(messages, list) or not any(isinstance(m, dict) and "anthropic_thinking" in m for m in messages):
            return payload
        cleaned = [{k: v for k, v in m.items() if k != "anthropic_thinking"} if isinstance(m, dict) else m for m in messages]
        return {**payload, "messages": cleaned}


@dataclass(repr=False)
class OpenAITarget(ChatTarget):
    """A direct call to an OpenAI-compatible provider with the server-held key."""

    provider_name: str = ""
    url: str = ""
    upstream_model: str = ""
    base_url: str = ""
    headers: Dict[str, str] = field(default_factory=dict, repr=False)
    _key: Optional[str] = field(default=None, repr=False)
    kind: str = "openai"
    wraps_errors: bool = True
    usage: Optional[dict] = None

    def __repr__(self) -> str:
        return f"OpenAITarget(provider={self.provider_name!r}, model={self.upstream_model!r})"

    def prepare(self, payload: dict) -> dict:
        return openai_compat.build_body(payload, self.upstream_model, self.base_url)

    def error_for(self, status, body):
        return openai_compat.error_for(self.provider_name, self.upstream_model, status, body, self._key)

    def connection_error(self):
        return openai_compat.connection_error(self.provider_name)

    def unreadable_error(self):
        return openai_compat.unreadable_error(self.provider_name)

    async def lines(self, response):
        async for line in response.aiter_lines():
            if line.startswith("data: ") and line != "data: [DONE]":
                try:
                    chunk = json.loads(line[6:])
                except ValueError:
                    chunk = None
                if isinstance(chunk, dict):
                    if chunk.get("error") is not None and not chunk.get("choices"):
                        raise self.error_for(None, chunk)
                    if isinstance(chunk.get("usage"), dict):
                        self.usage = chunk["usage"]
                        if not chunk.get("choices"):
                            continue  # the usage-only chunk is not a delta; the pipeline must not see it
            yield line

    def parse_json(self, data):
        if isinstance(data, dict):
            if data.get("error") is not None and not data.get("choices"):
                raise self.error_for(None, data)
            if isinstance(data.get("usage"), dict):
                self.usage = data["usage"]
        return data


TargetFactory = Callable[[dict, dict, str, Dict[str, str]], Awaitable[ChatTarget]]


def read_provider_key(provider: dict, required: bool = False, admin: bool = False) -> Optional[str]:
    """
    The provider's plaintext key, checked to be usable in a header, for the factory of a provider kind.

    `admin` selects the administrator's sentence (test and refresh); chat keeps "Ask an admin".

    Raises a `ProviderError` (fixed sentence, `from None`, no cause text) when the stored key cannot be decrypted, is not
    printable ASCII without whitespace, or is missing while `required`.
    """
    unreadable = KEY_UNREADABLE_ADMIN if admin else KEY_UNREADABLE.format(name=provider["name"])
    try:
        key = crypto.get_provider_key(provider["id"])
    except crypto.ProviderKeyError:
        raise ProviderError(unreadable) from None
    if key is None:
        if required:
            raise ProviderError(unreadable)
        return None
    if not key or not all(33 <= ord(c) <= 126 for c in key):
        raise ProviderError(unreadable)
    return key


async def check_address(provider: dict) -> None:
    """The SSRF check for a provider's address, with the provider's name in the refusal."""
    try:
        await check_provider_url(provider["base_url"])
    except ProviderError as e:
        raise ProviderError(f"{provider['name']}: {e.message}", retryable=e.retryable, detail=e.detail) from None


async def _proxy_factory(provider: dict, model: dict, proxy_url: str, proxy_headers: Dict[str, str]) -> ChatTarget:
    return ProxyTarget(url=proxy_url + PROXY_CHAT_PATH, headers=proxy_headers, upstream_model=model["model_id"])


async def _openai_factory(provider: dict, model: dict, proxy_url: str, proxy_headers: Dict[str, str]) -> ChatTarget:
    await check_address(provider)
    key = read_provider_key(provider)
    return OpenAITarget(provider_name=provider["name"], url=openai_compat.build_url(provider["base_url"]),
                        upstream_model=model["model_id"], base_url=provider["base_url"],
                        headers=openai_compat.build_headers(key), _key=key)


async def _anthropic_factory(provider: dict, model: dict, proxy_url: str, proxy_headers: Dict[str, str]) -> ChatTarget:
    from backend.providers import anthropic_target  # local import: anthropic_target imports this module

    return await anthropic_target.anthropic_factory(provider, model, proxy_url, proxy_headers)


TARGET_FACTORIES: Dict[str, TargetFactory] = {"llamacpp": _proxy_factory, "openai": _openai_factory,
                                              "anthropic": _anthropic_factory}


async def resolve_chat_target(model: str, proxy_url: str, proxy_headers: Dict[str, str]) -> ChatTarget:
    """
    The target for a chat's model string.

    A registry miss (an unknown, disabled or live-only llama.cpp id) and kind `llamacpp` go to the proxy with the model
    unchanged. Any other kind uses its factory in `TARGET_FACTORIES`; a kind without one raises a readable error. A database
    error propagates.
    """
    hit = registry.resolve_routing_id(model)
    if hit is None:
        return ProxyTarget(url=proxy_url + PROXY_CHAT_PATH, headers=proxy_headers, upstream_model=model)
    provider, model_row = hit
    factory = TARGET_FACTORIES.get(provider["kind"])
    if factory is None:
        raise ProviderError(NOT_AVAILABLE.format(name=provider["name"]))
    return await factory(provider, model_row, proxy_url, proxy_headers)
