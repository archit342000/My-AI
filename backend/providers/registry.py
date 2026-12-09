"""
The provider registry as the `/api/models` contract: routing ids, list entries, collision checks and the llama.cpp seed.

Pure functions over `db` (no Flask, no `requests`, no import of `backend.models`), so the blueprint, the admin routes and
later the engine share one definition of the routing-id rule and of the entry shape.
"""
from typing import Optional

from backend import config
from backend.database import db
from backend.logging import log_event
from backend.logging.logger import error_detail

LLAMACPP_PROVIDER_NAME = "llamacpp"
LLAMACPP_KIND = "llamacpp"
SEEDED_SETTING = "llamacpp_seeded"  # system setting, true once the first-start seed has completed
STATUS_VALUES = ("loaded", "loading", "unloaded", "available")
_CAPABILITY_KEYS = ("vision", "tools", "thinking")


def routing_id(provider: dict, model_id: str) -> str:
    """The id a client sends to pick this model: the model id itself for llama.cpp, `<provider name>/<model id>` otherwise."""
    if provider["kind"] == LLAMACPP_KIND:
        return model_id
    return f"{provider['name']}/{model_id}"


def _capabilities(stored: Optional[dict]) -> dict:
    stored = stored or {}
    caps = {key: stored.get(key) is True for key in _CAPABILITY_KEYS}
    if stored.get("embedding") is True:
        caps["embedding"] = True
    return caps


def model_entry(provider: dict, model: dict, status: str) -> dict:
    """One contract entry. The only place the entry shape and the capability normalisation live."""
    return {
        "id": routing_id(provider, model["model_id"]),
        "object": "model",
        "provider": {"id": provider["id"], "name": provider["name"], "kind": provider["kind"]},
        "model": model["model_id"],
        "context_window": model.get("context_window"),
        "capabilities": _capabilities(model.get("capabilities")),
        "status": {"value": status},
    }


def _window(value) -> Optional[int]:
    """A usable context window (positive integer) or None."""
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def _live_only_model(model_id: str, model_config: Optional[dict]) -> dict:
    """A registry-shaped model for an id the live llama.cpp server reports that the registry lacks (metadata from the proxy config)."""
    metadata = ((model_config or {}).get("model_metadata") or {}).get(model_id)
    metadata = metadata if isinstance(metadata, dict) else {}
    window = _window(metadata.get("context_window"))
    caps = metadata.get("capabilities")
    caps = {k: v for k, v in caps.items() if isinstance(k, str) and isinstance(v, bool)} if isinstance(caps, dict) else {}
    return {"model_id": model_id, "context_window": window, "capabilities": caps}


def list_model_entries(live_status: Optional[dict] = None, model_config: Optional[dict] = None) -> list:
    """
    The contract's `data` list: enabled providers' enabled models, llama.cpp first, then providers by name, models by id.

    `live_status` maps a llama.cpp model id to its live status value, or is None when the live list could not be read
    (llama.cpp models are then `unloaded`). A model the live server reports that the enabled `llamacpp` provider's
    registry lacks entirely (not even as a disabled row) is listed too, with its bare id and the window and capabilities
    from `model_config["model_metadata"]`; a registry row always wins. A duplicate routing id is skipped and logged.
    """
    providers = db.list_providers(enabled_only=True)
    providers.sort(key=lambda p: (p["kind"] != LLAMACPP_KIND, p["name"].lower()))
    models_by_provider: dict = {}
    for model in db.list_provider_models(enabled_only=True):
        models_by_provider.setdefault(model["provider_id"], []).append(model)

    groups, seen = [], set()
    for provider in providers:
        rows = []
        for model in sorted(models_by_provider.get(provider["id"], []), key=lambda m: m["model_id"]):
            rid = routing_id(provider, model["model_id"])
            if rid in seen:
                log_event("model_list_duplicate_id", {"routing_id": rid, "provider_id": provider["id"]})
                continue
            seen.add(rid)
            rows.append(model)
        groups.append((provider, rows))

    for provider, rows in groups:
        if provider["kind"] != LLAMACPP_KIND or not live_status:
            continue
        registered = {m["model_id"] for m in db.list_provider_models(provider["id"])}
        for model_id in live_status:
            if model_id in registered:
                continue
            if model_id in seen:
                log_event("model_list_duplicate_id", {"routing_id": model_id, "provider_id": provider["id"], "live_only": True})
                continue
            seen.add(model_id)
            rows.append(_live_only_model(model_id, model_config))
        rows.sort(key=lambda m: m["model_id"])

    entries = []
    for provider, rows in groups:
        for model in rows:
            if provider["kind"] == LLAMACPP_KIND:
                status = (live_status or {}).get(model["model_id"], "unloaded")
            else:
                status = "available"
            entries.append(model_entry(provider, model, status))
    return entries


def has_enabled_llamacpp() -> bool:
    """True when an enabled `llamacpp` provider exists (only then is the live llama.cpp status worth reading)."""
    return any(p["kind"] == LLAMACPP_KIND for p in db.list_providers(enabled_only=True))


def resolve_routing_id(rid) -> Optional[tuple]:
    """
    Exact lookup of a routing id among the enabled registry models: `(provider, model)` or None. Never parses the string.

    A live-only llama.cpp model (listed by `list_model_entries` but without a registry row) is not found here: the caller
    that routes chats must send an unregistered bare id to the enabled `llamacpp` provider itself.
    """
    if not isinstance(rid, str):
        return None
    providers = {p["id"]: p for p in db.list_providers(enabled_only=True)}
    for model in db.list_provider_models(enabled_only=True):
        provider = providers.get(model["provider_id"])
        if provider is not None and routing_id(provider, model["model_id"]) == rid:
            return provider, model
    return None


def routing_conflict(provider_name: str, kind: str, model_ids, exclude_provider_id: Optional[str] = None) -> Optional[str]:
    """
    The first routing id that `model_ids` of a provider with this name and kind would share with another provider's model
    (enabled or not), or None. Pass `exclude_provider_id` to ignore the provider's own rows when it is renamed or edited.
    """
    candidate = {routing_id({"name": provider_name, "kind": kind}, model_id) for model_id in model_ids}
    if not candidate:
        return None
    providers = {p["id"]: p for p in db.list_providers() if p["id"] != exclude_provider_id}
    for model in db.list_provider_models():
        provider = providers.get(model["provider_id"])
        if provider is None:
            continue
        rid = routing_id(provider, model["model_id"])
        if rid in candidate:
            return rid
    return None


def _seed_models(model_config: dict) -> dict:
    """Seed rows from the proxy config: model id to `(context window, capabilities)`, in config order, each id once."""
    research = model_config.get("research") or {}
    general = model_config.get("general") or {}
    metadata = model_config.get("model_metadata") or {}
    vision_ids = {research.get("vision"), general.get("vision"), general.get("vision2"), general.get("vision_small")}
    vision_ids.discard(None)
    chat_ids = [research.get("main"), research.get("vision"), *general.values()]
    embedding_id = model_config.get("embedding")
    rows = {}
    for model_id in [*chat_ids, embedding_id]:
        if not isinstance(model_id, str) or not model_id or model_id in rows:
            continue
        window = _window((metadata.get(model_id) or {}).get("context_window"))
        if model_id == embedding_id:
            caps = {"vision": False, "tools": False, "thinking": False, "embedding": True}
        else:
            # The proxy config has no capability data besides the role map: chat models are assumed to support tools.
            caps = {"vision": model_id in vision_ids, "tools": True, "thinking": False}
        rows[model_id] = (window, caps)
    return rows


def seed_llamacpp_provider(model_config: dict) -> None:
    """
    Create the built-in `llamacpp` provider and its models from the proxy model config, once.

    The system setting `llamacpp_seeded` is written last; when it exists the function returns, so an admin's edits and
    deletions survive restarts and nothing is re-added. A crash before the marker repeats the seed harmlessly: only
    absent rows are inserted. The name `llamacpp` held by a provider of another kind logs a `llamacpp_seed_skipped` event and seeds nothing.
    """
    if db.setting_exists(SEEDED_SETTING):
        return
    provider = next((p for p in db.list_providers() if p["kind"] == LLAMACPP_KIND), None)
    if provider is None:
        held = db.get_provider_by_name(LLAMACPP_PROVIDER_NAME)
        if held is not None:
            log_event("llamacpp_seed_skipped", {"reason": "name_in_use", "provider_id": held["id"], "kind": held["kind"]})
            return
        try:
            provider = db.create_provider(LLAMACPP_PROVIDER_NAME, LLAMACPP_KIND, config.AI_PROXY_URL)
        except ValueError as error:  # a worker that seeded at the same time won the name; use its provider
            provider = db.get_provider_by_name(LLAMACPP_PROVIDER_NAME)
            if provider is None or provider["kind"] != LLAMACPP_KIND:
                log_event("llamacpp_seed_skipped", {"reason": "create_failed", "error_detail": error_detail(error)})
                return
    existing = {m["model_id"] for m in db.list_provider_models(provider["id"])}
    for model_id, (window, caps) in _seed_models(model_config).items():
        if model_id in existing:
            continue
        clash = routing_conflict(provider["name"], provider["kind"], [model_id], exclude_provider_id=provider["id"])
        if clash:
            log_event("llamacpp_seed_model_skipped", {"model_id": model_id, "reason": "routing_id_in_use"})
            continue
        db.upsert_provider_model(provider["id"], model_id, context_window=window, capabilities=caps)
    db.set_setting(SEEDED_SETTING, True)
