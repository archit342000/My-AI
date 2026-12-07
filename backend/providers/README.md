# backend/providers
**Role:** model-provider support: encryption of provider API keys at rest, the registry-to-contract logic behind `GET /api/models`, the admin `/api/providers` API, the routing of chat calls to llama.cpp or an OpenAI-compatible provider, and the pure translation of the pipeline's requests to the Anthropic Messages API.

## 📄 Core Files
| File | Purpose | Key Symbols/Exports |
| :--- | :--- | :--- |
| `crypto.py` | The only module that turns a plaintext provider key into a stored `v1.` token and back (AES-256-GCM, key derived with HKDF from the `PROVIDER_KEY_SECRET` Docker secret, provider id as associated data). Errors carry fixed messages; nothing is logged. `check_provider_secret()` runs at startup and stops the app when a stored key cannot be decrypted. | `set_provider_key`, `clear_provider_key`, `get_provider_key`, `check_provider_secret`, `ProviderKeyError` |
| `registry.py` | Pure functions over `db` (no Flask): the routing-id rule (bare id for llama.cpp, `<provider name>/<model>` otherwise), the list entry shape, enabled-only listing with live llama.cpp status and live-only llama.cpp models, exact `resolve_routing_id`, write-time `routing_conflict`, and the once-only `seed_llamacpp_provider` (guarded by the `llamacpp_seeded` setting). | `list_model_entries`, `resolve_routing_id`, `routing_id`, `routing_conflict`, `seed_llamacpp_provider` |
| `routing.py` | Where a chat's model goes: `resolve_chat_target` gives a `ProxyTarget` (llama.cpp, and any registry miss, so live-only models keep working by bare id) or an `OpenAITarget` (direct call, bearer key). `TARGET_FACTORIES` maps a kind to its factory; the Anthropic story registers `anthropic` there (until then it raises a readable "not available yet" error). | `resolve_chat_target`, `ChatTarget`, `TARGET_FACTORIES`, `read_provider_key` |
| `openai_compat.py` | Pure OpenAI helpers: the URL (stored `base_url` includes the version path, such as `/v1`, plus `/chat/completions`), headers, the allow-listed request body, and the fixed error sentences (never upstream text). `OPENAI_API_HOST` is the one hardcoded provider fact: that host gets `max_completion_tokens` and no sampling parameters. | `build_body`, `error_for`, `parse_error_payload`, `OPENAI_API_HOST` |
| `anthropic_request.py` | Pure `to_anthropic_request()`: the engine chat payload to an Anthropic Messages request body (no network, no SDK). Raises `AnthropicRequestError` for anything not representable. | `to_anthropic_request`, `AnthropicRequestError` |
| `url_check.py` | The SSRF check for a provider address (http(s) only, no credentials, every resolved address public), with no opt-out; local servers use kind `llamacpp`. Tests patch `backend.providers.routing.check_provider_url` instead of reaching loopback. | `check_provider_url` |
| `router.py` | Admin-only `/api/providers` blueprint: providers, their models, and `PUT\|DELETE .../key` (keys write-only; responses carry `has_key`). Request bodies are Pydantic models that forbid unknown fields. | `providers_bp` |

## 🧪 Testing
| Test File | Scope |
| :--- | :--- |
| `tests/test_crypto.py` | Round trip, tamper and wrong-secret failures, no plaintext at rest, no key or secret in errors or logs, the startup check. |
| `tests/test_registry.py` | Entry shape, ordering, enabled-only, live status, live-only and shadowed models, routing ids and collisions, the one-time seed. |
| `tests/test_routing.py`, `test_openai_compat.py`, `test_url_check.py` | Targets and the factory seam, request building and error table (no key or upstream text), the address check. |
| `tests/test_anthropic_request.py` | Unit tests per function, every raise path, and the static JSON fixtures in `tests/fixtures/anthropic_request/`. |
| `tests/fake_openai.py`, `test_fake_openai.py` | A threaded fake OpenAI server used by the engine and pipeline tests. |
| `tests/test_router.py` | CRUD, write-only keys (never in a response, log or row), unknown fields, conflicts, `403` for non-admins. |

*   **Run Tests:** `EMBEDDING_URL="http://mock" AI_URL="http://mock" AI_API_KEY="dummy" PYTHONPATH=. ./venv/bin/python -m pytest backend/providers/`

## 🧩 Architectural Context
*   The database wrapper (`backend/database/wrapper/provider_ops.py`) stores and returns only the ciphertext token; this module is the only plaintext handler. `get_provider_key` is for the code that calls a provider and its result is never sent to a client.
*   Storage layout and the lost-secret recovery: `docs/data.md`.

## Anthropic request translation (`anthropic_request.py`)
*   **Flow:** the payload `InferenceEngine` builds after `_normalize_messages` (model without routing prefix, messages, optional parameters) goes in; a plain JSON-serializable dict comes out and the input is never mutated.
*   **Config:** `ANTHROPIC_DEFAULT_MAX_TOKENS` (max_tokens when the request has none) and `ANTHROPIC_DEFAULT_THINKING_BUDGET` (budget for older models), both in `backend/config.py`.

## Conventions
*   **Raise policy:** anything not representable raises `AnthropicRequestError` (a `ValueError`), with a message written for people: it names the field, message position, tool or mime type, and never holds keys or message bodies (a short field value such as a role or mime type may be named). Plain dicts are used instead of Pydantic (owner decision: the input is the engine's in-process payload, the output a provider body). A key set to None counts as absent. Unknown top-level keys raise, so a new pipeline parameter fails in tests; add it to the dropped set.
*   **Repairs (deterministic, pinned by fixtures):** without tool definitions in the request, historical tool calls and results are sent as text (the API rejects tool blocks without `tools`); unusable tool-call arguments become `{"raw_arguments": text}`; a missing, empty or repeated tool-call id gets `call_<n>`; a call no tool message answers gets an `is_error` tool_result; a tool message that answers no call becomes a text block; an unsupported image type (such as heic) becomes a text placeholder.
*   **Value adjustments:** blank text is never sent; tool-call ids are sanitized to letters, digits, underscore and hyphen (64 max); system messages are joined at the top (their position is not kept); tool_result blocks come first in a user message; empty tool content omits the content key; effort above high is lowered to high when thinking is off on the between-tools and adaptive families (always-on models keep it), and xhigh to high on the 4.6 models; signed thinking blocks of consecutive assistant messages are all sent first in the merged turn; an assistant message with only thinking blocks is dropped; `reasoning_effort` minimal becomes low; the thinking budget is raised to 1024 and capped below max_tokens.
*   **Dropped controls:** temperature, top_p, top_k, min_p, penalties, seed, stream_options, tool_call_parser, thinking_profile and skip_compression are never sent (sampling parameters are rejected by the newest models). Forced tool_choice and json_object response_format raise.
*   **Thinking:** chosen by explicit model-family id sets in the module (unknown ids send no thinking or effort; an explicit `reasoning_effort` for an unknown or budget-family model raises; `thinking_budget_tokens` is read only for the budget family; of `chat_template_kwargs` only `enable_thinking` is read, the rest is ignored). A stored tool call whose name is invalid raises when the request has tools (without tools the name is sent as text). Plain `reasoning_content` is never replayed. Signed blocks an assistant message carries under `anthropic_thinking` are sent unchanged, first in that turn; when absent, none are sent.
*   **Remote images:** http(s) image URLs are passed to Anthropic, which fetches them; this server does not.
