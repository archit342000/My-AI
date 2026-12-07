# backend/models
**Role:** Backend-side view of the model registry: exposes model configuration to the app, serves the `GET /api/models` list, and forwards model-management requests to the inference proxy.

## 📄 Core Files
| File | Purpose | Key Symbols/Exports |
| :--- | :--- | :--- |
| `__init__.py` | Model config loading, per-role model getters, the `GET /api/models` aggregate list (`list_models`: provider registry entries from `backend/providers/registry.py` plus the live llama.cpp status and any live-only llama.cpp model; open to every user; contract in `docs/standards/api.md`, fixture `tests/fixtures/models_response.json`), and the `/api/models/*` pass-through (load, unload and other non-GET calls are admin only; the caller's Access JWT, cookies and Authorization are never forwarded). | `models_bp`, `list_models`, `load_model_config`, `get_embedding_model`, `get_model_metadata` |

## 🧩 Architectural Context
*   **Dependencies:** `backend.config` (`AI_PROXY_URL`), `backend.providers.registry`, `requests`.
*   **Flow:** Model lifecycle (loading, unloading, swapping) and the registry live in `inference_proxy/`. `load_model_config()` fetches `/api/models/config` from the proxy, caches it, and falls back to `inference_proxy/config.json`, then to a hardcoded default. `GET /api/models` reads the proxy's live model list (timeout `MODEL_LIST_LIVE_TIMEOUT_SECONDS`; when it cannot be read the failure is logged and llama.cpp models are `unloaded`) and merges it into the registry. All other `/api/models/*` requests are streamed through to the proxy unchanged.

## 🛠️ Usage & Conventions
*   **Registry-first:** select models through the getters (`get_general_text_model`, and so on); never hardcode model names.
*   **Tests:** `tests/test_models.py` (list contract, fixture equality, pass-through).
