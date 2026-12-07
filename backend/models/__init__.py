import os
import json
from typing import Optional
from flask import Blueprint, request, Response, jsonify
import requests

from backend import config
from backend.auth.context import forbid_non_admin
from backend.logging.logger import error_detail, log_event
from backend.database import db
from backend.error_handling import ProviderError
from backend.providers import registry
from backend.providers.registry import STATUS_VALUES, has_enabled_llamacpp, list_model_entries

models_bp = Blueprint('models', __name__)

def __getattr__(name: str):
    if name == 'PROXY_URL':
        return config.AI_PROXY_URL.rstrip("/")
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

DEFAULT_HARDCODED_CONFIG = {
    "research": {
        "main": "NVIDIA/NVIDIA-Nemotron-3-Nano-30B-A3B-UD-Q4_K_XL"
    },
    "general": {
        "text": "NVIDIA/NVIDIA-Nemotron-3-Nano-30B-A3B-UD-Q4_K_XL",
        "vision": "Qwen/Qwen3.6-35B-A3B-UD-Q4_K_XL",
        "vision2": "Qwen/Qwen3.5-122B-A10B-UD-Q2_K_XL",
        "vision_small": "Google/Gemma4-26B-A4B-it",
        "coder": "Qwen/Qwen3-Coder-Next-UD-Q4_K_XL"
    },
    "embedding": "embeddinggemma/embeddinggemma-300M-Q8_0",
    "embedding_tokenizer": "google/embeddinggemma-300m",
    "model_metadata": {
        "NVIDIA/NVIDIA-Nemotron-3-Nano-30B-A3B-UD-Q4_K_XL": {
            "context_window": 1048576,
            "tokenizer": "nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-BF16"
        },
        "Qwen/Qwen3.6-35B-A3B-UD-Q4_K_XL": {
            "context_window": 262144,
            "tokenizer": "Qwen/Qwen3.6-35B-A3B"
        },
        "Qwen/Qwen3.5-122B-A10B-UD-Q2_K_XL": {
            "context_window": 262144,
            "tokenizer": "Qwen/Qwen3.5-122B-A10B"
        },
        "Google/Gemma4-26B-A4B-it": {
            "context_window": 150000,
            "tokenizer": "google/gemma-4-26B-A4B-it"
        },
        "Qwen/Qwen3-Coder-Next-UD-Q4_K_XL": {
            "context_window": 262144,
            "tokenizer": "Qwen/Qwen3-Coder-Next"
        }
    }
}

# Never sent upstream: the caller's identity and session.
_NOT_FORWARDED_HEADERS = {'host', 'cookie', 'authorization', 'cf-access-jwt-assertion'}


def _live_llamacpp_status():
    """
    The live llama.cpp model status from the inference proxy: `{model id: status value}`, or None when it cannot be read.

    This is the one boundary that is tolerated: a proxy that is down must not hide the remote providers' models, so the
    failure is logged (with its detail) and the list reports llama.cpp models as `unloaded`. An entry with a missing or
    unknown status counts as `unloaded` and is logged too.
    """
    url = f"{config.AI_PROXY_URL.rstrip('/')}/api/models/"
    try:
        response = requests.get(url, timeout=config.MODEL_LIST_LIVE_TIMEOUT_SECONDS)
        if response.status_code != 200:
            raise ValueError(f"unexpected status {response.status_code}")
        body = response.json()
        rows = body.get('data') if isinstance(body, dict) else None
        if not isinstance(rows, list):
            raise ValueError("response has no data list")
    except (requests.RequestException, ValueError) as e:
        log_event('model_list_live_status_failed', {'error_detail': error_detail(e)})
        return None
    live = {}
    for row in rows:
        model_id = row.get('id') if isinstance(row, dict) else None
        if not isinstance(model_id, str) or not model_id:
            log_event('model_list_live_status_skipped', {'reason': 'entry without a string id'})
            continue
        status = row.get('status')
        value = status.get('value') if isinstance(status, dict) else None
        if value not in STATUS_VALUES:
            log_event('model_list_live_status_unknown', {'model_id': model_id})
            value = 'unloaded'
        live[model_id] = value
    return live


@models_bp.route('', methods=['GET'])
@models_bp.route('/', methods=['GET'], endpoint='list_models_slash')
def list_models():
    """
    `GET /api/models`: the model list of the contract in `docs/standards/api.md`, open to every signed-in user.

    Registry models (enabled providers and models) with the live llama.cpp status merged in; a llama.cpp model the live
    server has but the registry lacks is listed too. OPTIONS and HEAD on this path are answered here, like GET.
    """
    live = _live_llamacpp_status() if has_enabled_llamacpp() else None  # no llama.cpp provider: do not wait on the proxy
    return jsonify({'data': list_model_entries(live, load_model_config())})


# The root paths keep their non-GET methods pass-through; GET and OPTIONS there belong to `list_models`.
@models_bp.route('/<path:path>', methods=['GET', 'POST', 'PUT', 'DELETE', 'OPTIONS'])
@models_bp.route('/', defaults={'path': ''}, endpoint='pass_through_slash', methods=['POST', 'PUT', 'DELETE'], provide_automatic_options=False)
@models_bp.route('', defaults={'path': ''}, methods=['POST', 'PUT', 'DELETE'], provide_automatic_options=False)
def pass_through(path):
    """
    Stateless pass-through forwarding /api/models requests to the proxy microservice.

    GET on the other `/api/models/*` paths (for example `/config`) is open to every user; loading, unloading and any other change is admin only. The
    caller's identity (the Access JWT, cookies, Authorization) is never forwarded: the proxy uses its own keys.
    """
    if request.method not in ('GET', 'HEAD'):
        denied = forbid_non_admin()
        if denied:
            return denied
    url = f"{config.AI_PROXY_URL.rstrip('/')}/api/models/{path}"
    headers = {key: value for key, value in request.headers if key.lower() not in _NOT_FORWARDED_HEADERS}
    response = requests.request(
        method=request.method,
        url=url,
        headers=headers,
        data=request.get_data(),
        params=request.args,
        allow_redirects=False,
        stream=True
    )
    
    def generate():
        for chunk in response.iter_content(chunk_size=4096):
            yield chunk

    return Response(
        generate(),
        status=response.status_code,
        headers={key: value for key, value in response.headers.items() if key.lower() not in ['content-encoding', 'transfer-encoding']}
    )

# -------------------------------------------------------------------------
# Static Config Helpers
# -------------------------------------------------------------------------

_cached_config = None

def load_model_config() -> dict:
    global _cached_config
    if _cached_config is not None:
        return _cached_config
    
    proxy_url = config.AI_PROXY_URL.rstrip("/")
    try:
        url = f"{proxy_url}/api/models/config"
        response = requests.get(url, timeout=5)
        response.raise_for_status()
        _cached_config = response.json()
        return _cached_config
    except Exception as e:
        import logging
        logging.warning(f"Failed to fetch model config from proxy: {e}. Trying local fallback.")
        
        try:
            config_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "inference_proxy", "config.json"))
            with open(config_path, 'r', encoding='utf-8') as f:
                _cached_config = json.load(f)
                return _cached_config
        except Exception as fe:
            logging.error(f"Failed to load local config.json fallback: {fe}. Falling back to default hardcoded config.")
            _cached_config = DEFAULT_HARDCODED_CONFIG
            return _cached_config

def get_embedding_model() -> str:
    return load_model_config()['embedding']

def get_research_main_model() -> str:
    return load_model_config()['research']['main']

def get_research_vision_model() -> str:
    cfg = load_model_config()
    return cfg['research'].get('vision') or cfg['general']['vision']

def get_general_text_model() -> str:
    return load_model_config()['general']['text']

def get_general_vision_model() -> str:
    return load_model_config()['general']['vision']

def get_general_vision2_model() -> str:
    return load_model_config()['general']['vision2']

def get_general_coder_model() -> str:
    return load_model_config()['general']['coder']

def _config_model_metadata(model_name: str) -> dict:
    """The proxy config's metadata for a model (exact key, HF-name map, then a case-insensitive match); raises `ValueError` when absent."""
    config_data = load_model_config()
    metadata = config_data.get("model_metadata", {})
    if model_name in metadata:
        return metadata[model_name]
    
    hf_mapping = {
        "nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-BF16": "NVIDIA/NVIDIA-Nemotron-3-Nano-30B-A3B-UD-Q4_K_XL",
        "Qwen/Qwen3.6-35B-A3B": "Qwen/Qwen3.6-35B-A3B-UD-Q4_K_XL",
        "Qwen/Qwen3.5-122B-A10B": "Qwen/Qwen3.5-122B-A10B-UD-Q2_K_XL",
        "google/gemma-4-26B-A4B-it": "Google/Gemma4-26B-A4B-it",
        "Qwen/Qwen3-Coder-Next": "Qwen/Qwen3-Coder-Next-UD-Q4_K_XL"
    }
    mapped_name = hf_mapping.get(model_name)
    if mapped_name and mapped_name in metadata:
        return metadata[mapped_name]
    
    for k, v in metadata.items():
        if k.lower() == model_name.lower() or v.get("tokenizer", "").lower() == model_name.lower():
            return v
            
    raise ValueError(f"Model metadata not found for model: '{model_name}'")


def get_model_metadata(model_name: str) -> dict:
    """
    The metadata compaction needs for a model: `context_window` and, when the model has a tokenizer, `tokenizer`.

    A registry model (enabled provider and model) takes its window from the registry, an admin edit winning over the
    proxy config; a `llamacpp` one keeps the config's other keys. A result without a `tokenizer` gets
    `approximate_tokens: True`, so tokens are estimated (`count_chat_tokens` in `backend/rag/token_counter.py` needs a
    `tokenizer` and is only called for models without that marker). Any other id (a live-only llama.cpp model, a disabled one) is
    read from the proxy config as before. Raises `ValueError` when no window is known, so compaction is skipped.
    """
    hit = registry.resolve_routing_id(model_name)
    if hit is None:
        return _config_model_metadata(model_name)
    provider, model = hit
    metadata = {}
    if provider["kind"] == registry.LLAMACPP_KIND:
        try:
            metadata = dict(_config_model_metadata(model["model_id"]))
        except ValueError:
            metadata = {}
    window = model.get("context_window")
    if window is not None:
        metadata["context_window"] = window
    if metadata.get("context_window") is None:
        raise ValueError(f"Model metadata not found for model: '{model_name}'")
    if not metadata.get("tokenizer"):
        metadata["approximate_tokens"] = True
    return metadata


_NO_MODEL_MESSAGE = "No model is selected for this chat. Pick a model and try again."
_MODEL_NAME_LIMIT = 100


def _is_registered(model: str) -> bool:
    """True when the routing id belongs to a registry model, enabled or not."""
    providers = {p["id"]: p for p in db.list_providers(enabled_only=False)}
    for row in db.list_provider_models(enabled_only=False):
        provider = providers.get(row["provider_id"])
        if provider is not None and registry.routing_id(provider, row["model_id"]) == model:
            return True
    return False


def ensure_model_available(model: Optional[str]) -> None:
    """
    Raise `ProviderError` unless a turn on this model can start; the one place that decides "the model no longer exists".

    Available: an enabled registry model, or an id the live llama.cpp server lists that the registry does not hold. A
    disabled model or provider is unavailable even when the live server lists it (the registry entry wins). When the live
    list cannot be read the turn is let through (a warning is logged) and llama.cpp answers for itself. Does db and
    network work: call it from a worker thread.
    """
    if not isinstance(model, str) or not model.strip():
        raise ProviderError(_NO_MODEL_MESSAGE)
    if registry.resolve_routing_id(model) is not None:
        return
    unavailable = ProviderError(
        f"The model '{model[:_MODEL_NAME_LIMIT]}' is no longer available: it was removed or disabled. Pick another model and try again."
    )
    if _is_registered(model):
        raise unavailable
    live = _live_llamacpp_status()
    if live is None:
        log_event("model_check_live_list_unreadable", {"model": model[:_MODEL_NAME_LIMIT]})
        return
    if model not in live:
        raise unavailable
