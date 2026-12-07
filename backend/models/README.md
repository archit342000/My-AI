# backend/models
**Role:** Backend-side view of the model registry: exposes model configuration to the app, serves the `GET /api/models` list, and forwards model-management requests to the inference proxy.

## 📄 Core Files
| File | Purpose | Key Symbols/Exports |
| :--- | :--- | :--- |
| `__init__.py` | Model config loading, per-role model getters, the `GET /api/models` aggregate list (`list_models`: provider registry entries from `backend/providers/registry.py` plus the live llama.cpp status and any live-only llama.cpp model; open to every user; contract in `docs/standards/api.md`, fixture `tests/fixtures/models_response.json`), and the `/api/models/*` pass-through (load, unload and other non-GET calls are admin only; the caller's Access JWT, cookies and Authorization are never forwarded). | `models_bp`, `list_models`, `load_model_config`, `get_embedding_model`, `get_model_metadata`, `ensure_model_available` |

## 🧩 Architectural Context
*   **Dependencies:** `backend.config` (`AI_PROXY_URL`), `backend.providers.registry`, `requests`.
*   **Flow:** Model lifecycle (loading, unloading, swapping) and the registry live in `inference_proxy/`. `load_model_config()` fetches `/api/models/config` from the proxy, caches it, and falls back to `inference_proxy/config.json`, then to a hardcoded default. `GET /api/models` reads the proxy's live model list (timeout `MODEL_LIST_LIVE_TIMEOUT_SECONDS`; when it cannot be read the failure is logged and llama.cpp models are `unloaded`) and merges it into the registry. All other `/api/models/*` requests are streamed through to the proxy unchanged.

## 🛠️ Usage & Conventions
*   **Context windows:** `get_model_metadata` takes a registry model's `context_window` from the registry (an admin edit wins over the proxy config; llama.cpp keeps its config tokenizer). A model without a `tokenizer` gets `approximate_tokens: True`; an unknown window raises `ValueError`, so compaction is skipped. Other ids (live-only llama.cpp models) read the proxy config as before.
*   **Model check:** `ensure_model_available(model)` raises `ProviderError` for no model, or a model that was removed or disabled (naming it). An enabled registry model and a live llama.cpp model the registry lacks pass; when the live list cannot be read the turn is let through with a logged warning. It does db and network work: call it from a thread.
*   **Registry-first:** select models through the getters (`get_general_text_model`, and so on); never hardcode model names.
*   **Tests:** `tests/test_models.py` (list contract, fixture equality, pass-through).
