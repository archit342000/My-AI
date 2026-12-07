"""
Admin API for the provider registry: `/api/providers` (providers, their models and their write-only keys).

Every route is admin only (reads too: `base_url` is admin data). Keys are set and cleared only through
`PUT|DELETE /api/providers/<id>/key`, so no request writes two things; a response carries `has_key`, never a key.
Request bodies are parsed by the Pydantic models below (unknown fields are a `400`); the semantic rules (name, URL, window,
capability values) stay in the database wrapper. `POST .../test` and `POST .../refresh` call the provider (`probe.py`); a provider
that refuses is still `200` with `ok: false` and a fixed message. Error bodies are fixed messages; detail goes to the log.
"""
import asyncio
from typing import Optional

from flask import Blueprint, jsonify
from pydantic import BaseModel, ConfigDict, ValidationError

from backend.auth.context import forbid_non_admin
from backend.database import db
from backend.logging.logger import error_detail, log_event
from backend.providers import probe, registry
from backend.providers.crypto import ProviderKeyError, clear_provider_key, set_provider_key
from backend.utils import read_json_object

providers_bp = Blueprint('providers', __name__)

INVALID_REQUEST = "Invalid request. Check the field names and values."
INVALID_SETTINGS = "Invalid provider settings. Check the name, address and model values."
KEY_REJECTED = "The key was rejected or key encryption is not set up."
NOT_FOUND = "Provider not found."
MODEL_NOT_FOUND = "Model not found."
REFRESH_UNAVAILABLE = "Refresh is not available for this provider type."


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class CreateProviderBody(_Body):
    name: str
    kind: str
    base_url: str
    enabled: bool = True


class PatchProviderBody(_Body):
    name: Optional[str] = None
    base_url: Optional[str] = None
    enabled: Optional[bool] = None


class KeyBody(_Body):
    key: str


class CreateModelBody(_Body):
    model_id: str
    context_window: Optional[int] = None
    capabilities: dict[str, bool] = {}
    enabled: bool = True


class PatchModelBody(_Body):
    context_window: Optional[int] = None
    capabilities: dict[str, bool] = {}
    enabled: bool = True


class ProbeBody(_Body):
    """The test route takes no fields."""


class RefreshBody(_Body):
    enable_new: bool = False


@providers_bp.before_request
def admin_only():
    """The registry holds provider addresses and keys: admin only, for every current and future route."""
    return forbid_non_admin()


def _error(message: str, status: int):
    return jsonify({"error": message}), status


def _parse(body_class, required: bool = True):
    """The request body as a `body_class`, or `(None, error response)`. `required=False` accepts an absent body."""
    data, error = read_json_object(required=required)
    if error:
        return None, error
    try:
        return body_class.model_validate(data), None
    except ValidationError:  # the error text would quote the input (a key, for the key route); send a fixed message
        return None, _error(INVALID_REQUEST, 400)


def _invalid_settings(error: ValueError, action: str):
    log_event("provider_request_invalid", {"action": action, "error_detail": error_detail(error)})
    return _error(INVALID_SETTINGS, 400)


def _with_models(provider: dict) -> dict:
    return {**provider, "models": db.list_provider_models(provider["id"])}


def _reserved_name(name: str, kind: str) -> bool:
    """The name `llamacpp` belongs to the llama.cpp provider kind."""
    return name.strip().lower() == registry.LLAMACPP_PROVIDER_NAME and kind != registry.LLAMACPP_KIND


@providers_bp.route('', methods=['GET'])
@providers_bp.route('/', methods=['GET'], endpoint='list_providers_slash')
def list_providers():
    """All providers with their models."""
    return jsonify({"providers": [_with_models(p) for p in db.list_providers()]})


@providers_bp.route('', methods=['POST'])
@providers_bp.route('/', methods=['POST'], endpoint='create_provider_slash')
def create_provider():
    """Create a provider (no key: keys go through the key route)."""
    body, error = _parse(CreateProviderBody)
    if error:
        return error
    name = body.name.strip()
    if _reserved_name(name, body.kind):
        return _error("That name is reserved for the llama.cpp provider.", 409)
    if body.kind == registry.LLAMACPP_KIND and any(p["kind"] == registry.LLAMACPP_KIND for p in db.list_providers()):
        return _error("There is already a llama.cpp provider.", 409)
    if db.get_provider_by_name(name) is not None:
        return _error("A provider with that name already exists.", 409)
    try:
        provider = db.create_provider(name, body.kind, body.base_url, enabled=body.enabled)
    except ValueError as e:
        if db.get_provider_by_name(name) is not None:  # lost a race on the name
            return _error("A provider with that name already exists.", 409)
        return _invalid_settings(e, "create")
    return jsonify(_with_models(provider))


@providers_bp.route('/<provider_id>', methods=['GET'])
def get_provider(provider_id):
    """One provider with its models."""
    provider = db.get_provider(provider_id)
    if provider is None:
        return _error(NOT_FOUND, 404)
    return jsonify(_with_models(provider))


@providers_bp.route('/<provider_id>', methods=['PATCH'])
def update_provider(provider_id):
    """Change name, address or enabled flag (kind is fixed)."""
    body, error = _parse(PatchProviderBody)
    if error:
        return error
    provider = db.get_provider(provider_id)
    if provider is None:
        return _error(NOT_FOUND, 404)
    if body.name is not None:
        new_name = body.name.strip()
        if _reserved_name(new_name, provider["kind"]):
            return _error("That name is reserved for the llama.cpp provider.", 409)
        held = db.get_provider_by_name(new_name)
        if held is not None and held["id"] != provider_id:
            return _error("A provider with that name already exists.", 409)
        model_ids = [m["model_id"] for m in db.list_provider_models(provider_id)]
        clash = registry.routing_conflict(new_name, provider["kind"], model_ids, exclude_provider_id=provider_id)
        if clash:
            return _error("That name would give a model the same id as another provider's model.", 409)
    try:
        updated = db.update_provider(provider_id, name=body.name, base_url=body.base_url, enabled=body.enabled)
    except ValueError as e:
        return _invalid_settings(e, "update")
    return jsonify(_with_models(updated))


@providers_bp.route('/<provider_id>', methods=['DELETE'])
def delete_provider(provider_id):
    """Delete a provider; its models go with it."""
    if not db.delete_provider(provider_id):
        return _error(NOT_FOUND, 404)
    return jsonify({"success": True})


@providers_bp.route('/<provider_id>/key', methods=['PUT'])
def put_key(provider_id):
    """Store the provider key (encrypted); the response carries `has_key` only."""
    body, error = _parse(KeyBody)
    if error:
        return error
    try:
        found = set_provider_key(provider_id, body.key)
    except ProviderKeyError as e:  # fixed message, never the key
        log_event("provider_request_invalid", {"action": "set_key", "provider_id": provider_id, "error_detail": error_detail(e)})
        return _error(KEY_REJECTED, 400)
    if not found:
        return _error(NOT_FOUND, 404)
    return jsonify(db.get_provider(provider_id))


@providers_bp.route('/<provider_id>/key', methods=['DELETE'])
def delete_key(provider_id):
    """Remove the provider key."""
    if not clear_provider_key(provider_id):
        return _error(NOT_FOUND, 404)
    return jsonify(db.get_provider(provider_id))


@providers_bp.route('/<provider_id>/test', methods=['POST'])
async def test_provider(provider_id):
    """One cheap authenticated call to the provider; always `200` for a known provider, `ok` says whether it accepted."""
    _, error = _parse(ProbeBody, required=False)
    if error:
        return error
    provider = await asyncio.to_thread(db.get_provider, provider_id)
    if provider is None:
        return _error(NOT_FOUND, 404)
    return jsonify(await probe.check_connection(provider))


@providers_bp.route('/<provider_id>/refresh', methods=['POST'])
async def refresh_provider_models(provider_id):
    """Fetch the provider's model list and merge it into the registry (never overwrites an admin's edits)."""
    body, error = _parse(RefreshBody, required=False)
    if error:
        return error
    provider = await asyncio.to_thread(db.get_provider, provider_id)
    if provider is None:
        return _error(NOT_FOUND, 404)
    if provider["kind"] == registry.LLAMACPP_KIND:
        return _error(REFRESH_UNAVAILABLE, 400)
    try:
        return jsonify(await probe.refresh_models(provider, body.enable_new))
    except probe.ProviderGoneError:
        return _error(NOT_FOUND, 404)


@providers_bp.route('/<provider_id>/models', methods=['GET'])
def list_models(provider_id):
    """One provider's models."""
    if db.get_provider(provider_id) is None:
        return _error(NOT_FOUND, 404)
    return jsonify({"models": db.list_provider_models(provider_id)})


@providers_bp.route('/<provider_id>/models', methods=['POST'])
def create_model(provider_id):
    """Add a model to a provider; an existing id or a routing-id collision is `409`."""
    body, error = _parse(CreateModelBody)
    if error:
        return error
    provider = db.get_provider(provider_id)
    if provider is None:
        return _error(NOT_FOUND, 404)
    model_id = body.model_id.strip()
    if any(m["model_id"] == model_id for m in db.list_provider_models(provider_id)):
        return _error("That model already exists on the provider.", 409)
    if registry.routing_conflict(provider["name"], provider["kind"], [model_id], exclude_provider_id=provider_id):
        return _error("That model would have the same id as another provider's model.", 409)
    try:
        model = db.upsert_provider_model(provider_id, model_id, body.context_window, body.capabilities, body.enabled)
    except ValueError as e:
        return _invalid_settings(e, "create_model")
    return jsonify(model)


@providers_bp.route('/<provider_id>/models/<path:model_id>', methods=['PATCH'])
def update_model(provider_id, model_id):
    """Change the fields sent; an absent field is left alone."""
    body, error = _parse(PatchModelBody)
    if error:
        return error
    changes = {name: getattr(body, name) for name in body.model_fields_set}
    try:
        model = db.update_provider_model(provider_id, model_id, **changes)
    except ValueError as e:
        return _invalid_settings(e, "update_model")
    if model is None:
        return _error(MODEL_NOT_FOUND, 404)
    return jsonify(model)


@providers_bp.route('/<provider_id>/models/<path:model_id>', methods=['DELETE'])
def delete_model(provider_id, model_id):
    """Remove one model of a provider."""
    if not db.delete_provider_model(provider_id, model_id):
        return _error(MODEL_NOT_FOUND, 404)
    return jsonify({"success": True})
