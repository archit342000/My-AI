"""
Admin calls to a registered provider: the connection test and the model refresh (`POST /api/providers/<id>/test|refresh`).

Both make one authenticated list call (`GET <openai base>/models`, `GET <anthropic host>/v1/models`) after the same SSRF check
and key checks as a chat call (`routing.check_address`, `routing.read_provider_key`). The key goes only into the provider's
auth header. Every result is a fixed sentence: nothing from the provider's reply reaches a response or a log except integer
counts and the model ids a refresh validates and stores, and the key and address never do. Kind `llamacpp` is tested against the inference proxy and has no refresh.

The probe is a single call with no retry and no circuit breaker (an admin action reports the first failure at once), with an
explicit timeout, a size cap and an overall deadline. Redirects are not followed. A failure at any point before the write
leaves the registry untouched; the write is one transaction (`db.apply_provider_model_refresh`).
"""
import asyncio
import json
from dataclasses import dataclass
from typing import Any, List, Optional

import httpx

from backend import config
from backend.database import db
from backend.error_handling import ProviderError
from backend.logging.logger import error_detail, log_event
from backend.providers import anthropic_errors, anthropic_target, model_fetch, openai_compat, registry, routing

ACCEPTED = "{name} accepted the request."
# This page is the administrator's, so the sentence says what to do (the chat path says "Ask an admin").
ADDRESS_LOOKS_WRONG = "The address looks wrong. Check it and try again."
UNAVAILABLE = "{name} is unavailable right now. Try again later."
UNREADABLE = "{name} sent a response that could not be read."
TOO_MANY = "{name} returned too many models."
PROXY_MODELS_PATH = "/api/models/"
ANTHROPIC_PAGE_SIZE = 1000


class ProviderGoneError(Exception):
    """The provider was deleted between loading it and writing the refresh."""


@dataclass
class FetchResult:
    """The validated, de-duplicated list a provider returned and the number of entries dropped as unusable."""

    models: List[model_fetch.FetchedModel]
    dropped: int = 0


def _unreadable(provider: dict, detail: str) -> ProviderError:
    return ProviderError(UNREADABLE.format(name=provider["name"]), detail=detail)


def _list_error(provider: dict, key: Optional[str], status: int, body: Any) -> ProviderError:
    """The readable error for a failed list call. No message names a model; an unknown-model result means a wrong address."""
    name = provider["name"]
    if provider["kind"] == "anthropic":
        error = anthropic_errors.error_for(name, "", status, body)
    else:
        error = openai_compat.error_for(name, "", status, body, key)
    if status == 404 or "unknown model" in error.message:
        return ProviderError(ADDRESS_LOOKS_WRONG, detail=error.detail)
    return error


def _request(provider: dict, key: Optional[str], query: Optional[dict]) -> tuple:
    """`(url, headers, params)` of the list call for an `openai` or `anthropic` provider."""
    if provider["kind"] == "anthropic":
        return anthropic_target.api_root(provider["base_url"]) + "/v1/models", anthropic_target.request_headers(key), query
    return provider["base_url"].strip().rstrip("/") + "/models", openai_compat.build_headers(key), None


async def _prepare(provider: dict) -> Optional[str]:
    """The SSRF check, then the stored key (read off the event loop); a refusal is a readable `ProviderError`."""
    await routing.check_address(provider)
    return await asyncio.to_thread(routing.read_provider_key, provider, provider["kind"] == "anthropic", admin=True)


class _TooLarge(Exception):
    """A reply body past `PROVIDER_PROBE_MAX_BYTES`."""


async def _read_capped(response: httpx.Response) -> bytes:
    body = bytearray()
    async for chunk in response.aiter_bytes():
        body.extend(chunk)
        if len(body) > config.PROVIDER_PROBE_MAX_BYTES:
            raise _TooLarge()
    return bytes(body)


async def _get_json(client: httpx.AsyncClient, provider: dict, key: Optional[str], query: Optional[dict] = None) -> Any:
    """One list call; returns the decoded JSON of a 2xx reply or raises a `ProviderError` with a fixed sentence."""
    name = provider["name"]
    url, headers, params = _request(provider, key, query)
    try:
        async with client.stream("GET", url, headers=headers, params=params) as response:
            try:
                body = await _read_capped(response)
            except _TooLarge:
                raise _unreadable(provider, "unreadable=too_large") from None
            status = response.status_code
    except (httpx.HTTPError, httpx.InvalidURL):  # their text holds the address
        raise openai_compat.connection_error(name) from None
    if status >= 300:
        raise _list_error(provider, key, status, body)
    try:
        return json.loads(body)
    except (ValueError, RecursionError):  # RecursionError: absurdly nested JSON
        raise _unreadable(provider, "unreadable=not_json") from None


def _parse(provider: dict, parser, body: Any):
    try:
        return parser(body)
    except ValueError as e:
        raise _unreadable(provider, f"unreadable={type(e).__name__}") from None  # not error_detail: it could quote the input


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=config.PROVIDER_PROBE_TIMEOUT_SECONDS, follow_redirects=False)


async def _within_deadline(provider: dict, work):
    try:
        return await asyncio.wait_for(work, config.PROVIDER_PROBE_DEADLINE_SECONDS)
    except asyncio.TimeoutError:
        raise openai_compat.connection_error(provider["name"]) from None


async def _fetch_pages(provider: dict, key: Optional[str]) -> FetchResult:
    parser = model_fetch.parse_anthropic_page if provider["kind"] == "anthropic" else model_fetch.parse_openai_models
    models, seen, dropped, after = [], set(), 0, None
    async with _client() as client:
        for _ in range(config.PROVIDER_REFRESH_MAX_PAGES):
            query = None
            if provider["kind"] == "anthropic":
                query = {"limit": ANTHROPIC_PAGE_SIZE, **({"after_id": after} if after else {})}
            page = _parse(provider, parser, await _get_json(client, provider, key, query))
            dropped += page.dropped
            for model in page.models:
                if model.model_id not in seen:
                    seen.add(model.model_id)
                    models.append(model)
            if len(models) > config.PROVIDER_REFRESH_MAX_MODELS:
                raise ProviderError(TOO_MANY.format(name=provider["name"]), detail="too_many_models")
            if not page.has_more:
                return FetchResult(models, dropped)
            if page.last_id is None:
                raise _unreadable(provider, "unreadable=no_last_id")
            after = page.last_id
    raise ProviderError(TOO_MANY.format(name=provider["name"]), detail="too_many_pages")


async def fetch_provider_models(provider: dict) -> FetchResult:
    """The provider's whole model list (all pages), validated. Raises `ProviderError`; `ValueError` for kind `llamacpp`."""
    if provider["kind"] == registry.LLAMACPP_KIND:
        raise ValueError("kind llamacpp has no model fetch")
    key = await _prepare(provider)
    return await _within_deadline(provider, _fetch_pages(provider, key))


async def _test_provider(provider: dict) -> Optional[int]:
    """One list call proving address, key and protocol; the model count for an OpenAI-compatible list, else None."""
    key = await _prepare(provider)

    async def call():
        async with _client() as client:
            if provider["kind"] == "anthropic":
                _parse(provider, model_fetch.parse_anthropic_page, await _get_json(client, provider, key, {"limit": 1}))
                return None
            return len(_parse(provider, model_fetch.parse_openai_models, await _get_json(client, provider, key)).models)

    return await _within_deadline(provider, call())


async def _test_proxy(provider: dict) -> Optional[int]:
    """The llama.cpp provider is reachable when the inference proxy lists its models (an internal address by design)."""
    name = provider["name"]
    url = config.AI_PROXY_URL.rstrip("/") + PROXY_MODELS_PATH

    async def call():
        async with _client() as client:
            try:
                async with client.stream("GET", url) as response:
                    body, status = await _read_capped(response), response.status_code
            except (httpx.HTTPError, httpx.InvalidURL, _TooLarge):
                raise ProviderError(UNAVAILABLE.format(name=name), retryable=True, detail="connection") from None
        try:
            data = json.loads(body).get("data") if status < 300 else None
        except (ValueError, AttributeError, RecursionError):
            data = None
        if not isinstance(data, list):
            raise ProviderError(UNAVAILABLE.format(name=name), retryable=True, detail=f"status={status}")
        return len(data)

    return await _within_deadline(provider, call())


def _failure(provider: dict, event: str, error: ProviderError) -> dict:
    log_event(event, {"provider_id": provider["id"], "name": provider["name"], "kind": provider["kind"],
                      "detail": error.detail, "error": error_detail(error)})
    return {"ok": False, "message": error.message, "retryable": error.retryable}


async def check_connection(provider: dict) -> dict:
    """
    Test a provider: `{"ok": true, "message", "model_count"}` or `{"ok": false, "message", "retryable"}`.

    Only `ProviderError` is caught (the one class that carries wording for people); anything else propagates.
    """
    try:
        count = await (_test_proxy(provider) if provider["kind"] == registry.LLAMACPP_KIND else _test_provider(provider))
    except ProviderError as e:
        return _failure(provider, "provider_test_error", e)
    log_event("provider_test", {"provider_id": provider["id"], "name": provider["name"], "kind": provider["kind"],
                                "model_count": count})
    return {"ok": True, "message": ACCEPTED.format(name=provider["name"]), "model_count": count}


def apply_refresh(provider: dict, fetched: FetchResult, enable_new: bool) -> dict:
    """
    Merge a fetched list into the registry (blocking: run it in a worker thread) and return the summary.

    Raises `ProviderGoneError` when the provider no longer exists. See `model_fetch.plan_refresh` for the merge rules.
    """
    if provider["kind"] == registry.LLAMACPP_KIND:
        raise ValueError("kind llamacpp has no refresh")
    rows = db.list_provider_models(provider["id"], enabled_only=False)

    def conflicts(model_id: str) -> bool:
        return registry.routing_conflict(provider["name"], provider["kind"], [model_id], provider["id"]) is not None

    plan = model_fetch.plan_refresh(rows, fetched.models, enable_new, conflicts)
    added, updated = [], []
    try:
        if plan.to_add or plan.to_set_window:  # nothing to write: no write lock taken
            added, updated = db.apply_provider_model_refresh(provider["id"], plan.to_add, plan.to_set_window)
    except ValueError as e:
        if str(e) == "unknown provider" and db.get_provider(provider["id"]) is None:
            raise ProviderGoneError() from None
        raise
    if db.get_provider(provider["id"]) is None:  # deleted meanwhile and nothing was written
        raise ProviderGoneError()
    raced = (len(plan.to_add) - len(added)) + (len(plan.to_set_window) - len(updated))  # changed by someone else meanwhile
    return {"ok": True, "added": added, "updated": updated, "unchanged": plan.unchanged + raced, "missing": plan.missing,
            "skipped": plan.skipped + fetched.dropped, "models": db.list_provider_models(provider["id"])}


async def refresh_models(provider: dict, enable_new: bool = False) -> dict:
    """
    Fetch the provider's model list and merge it into the registry; the result carries the summary or a readable failure.

    Kind `llamacpp` is a programming error here (the route refuses it first). Raises `ProviderGoneError`.
    """
    try:
        fetched = await fetch_provider_models(provider)
    except ProviderError as e:
        return _failure(provider, "provider_refresh_error", e)
    result = await asyncio.to_thread(apply_refresh, provider, fetched, enable_new)
    log_event("provider_models_refreshed", {"provider_id": provider["id"], "name": provider["name"], "added": len(result["added"]),
                                            "updated": len(result["updated"]), "missing": len(result["missing"]),
                                            "skipped": result["skipped"]})
    return result
