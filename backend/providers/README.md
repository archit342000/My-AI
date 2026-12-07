# backend/providers
**Role:** model-provider support: encryption of provider API keys at rest, the registry-to-contract logic behind `GET /api/models`, and the admin `/api/providers` API.

## 📄 Core Files
| File | Purpose | Key Symbols/Exports |
| :--- | :--- | :--- |
| `crypto.py` | The only module that turns a plaintext provider key into a stored `v1.` token and back (AES-256-GCM, key derived with HKDF from the `PROVIDER_KEY_SECRET` Docker secret, provider id as associated data). Errors carry fixed messages; nothing is logged. `check_provider_secret()` runs at startup and stops the app when a stored key cannot be decrypted. | `set_provider_key`, `clear_provider_key`, `get_provider_key`, `check_provider_secret`, `ProviderKeyError` |
| `registry.py` | Pure functions over `db` (no Flask): the routing-id rule (bare id for llama.cpp, `<provider name>/<model>` otherwise), the list entry shape, enabled-only listing with live llama.cpp status and live-only llama.cpp models, exact `resolve_routing_id`, write-time `routing_conflict`, and the once-only `seed_llamacpp_provider` (guarded by the `llamacpp_seeded` setting). | `list_model_entries`, `resolve_routing_id`, `routing_id`, `routing_conflict`, `seed_llamacpp_provider` |
| `router.py` | Admin-only `/api/providers` blueprint: providers, their models, and `PUT\|DELETE .../key` (keys write-only; responses carry `has_key`). Request bodies are Pydantic models that forbid unknown fields. | `providers_bp` |

## 🧪 Testing
| Test File | Scope |
| :--- | :--- |
| `tests/test_crypto.py` | Round trip, tamper and wrong-secret failures, no plaintext at rest, no key or secret in errors or logs, the startup check. |
| `tests/test_registry.py` | Entry shape, ordering, enabled-only, live status, live-only and shadowed models, routing ids and collisions, the one-time seed. |
| `tests/test_router.py` | CRUD, write-only keys (never in a response, log or row), unknown fields, conflicts, `403` for non-admins. |

*   **Run Tests:** `EMBEDDING_URL="http://mock" AI_URL="http://mock" AI_API_KEY="dummy" PYTHONPATH=. ./venv/bin/python -m pytest backend/providers/`

## 🧩 Architectural Context
*   The database wrapper (`backend/database/wrapper/provider_ops.py`) stores and returns only the ciphertext token; this module is the only plaintext handler. `get_provider_key` is for the code that calls a provider and its result is never sent to a client.
*   Storage layout and the lost-secret recovery: `docs/data.md`.
