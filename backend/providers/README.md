# backend/providers
**Role:** model-provider support: encryption of provider API keys at rest.

## 📄 Core Files
| File | Purpose | Key Symbols/Exports |
| :--- | :--- | :--- |
| `crypto.py` | The only module that turns a plaintext provider key into a stored `v1.` token and back (AES-256-GCM, key derived with HKDF from the `PROVIDER_KEY_SECRET` Docker secret, provider id as associated data). Errors carry fixed messages; nothing is logged. `check_provider_secret()` runs at startup and stops the app when a stored key cannot be decrypted. | `set_provider_key`, `clear_provider_key`, `get_provider_key`, `check_provider_secret`, `ProviderKeyError` |

## 🧪 Testing
| Test File | Scope |
| :--- | :--- |
| `tests/test_crypto.py` | Round trip, tamper and wrong-secret failures, no plaintext at rest, no key or secret in errors or logs, the startup check. |

*   **Run Tests:** `EMBEDDING_URL="http://mock" AI_URL="http://mock" AI_API_KEY="dummy" PYTHONPATH=. ./venv/bin/python -m pytest backend/providers/`

## 🧩 Architectural Context
*   The database wrapper (`backend/database/wrapper/provider_ops.py`) stores and returns only the ciphertext token; this module is the only plaintext handler. `get_provider_key` is for the code that calls a provider and its result is never sent to a client.
*   Storage layout and the lost-secret recovery: `docs/data.md`.
