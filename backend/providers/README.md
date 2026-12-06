# backend/providers
**Role:** Pure translation modules between the pipeline's OpenAI-shape payloads and upstream model provider APIs. No network, no SDK.

## Layout
| File | Purpose |
| :--- | :--- |
| `anthropic_request.py` | `to_anthropic_request()`: engine chat payload to an Anthropic Messages request body. |

## Tests
| Test File | Scope |
| :--- | :--- |
| `tests/test_anthropic_request.py` | Unit tests per function, every raise path, and the static JSON fixtures in `tests/fixtures/anthropic_request/`. |

*   **Run Tests:** `EMBEDDING_URL="http://mock" AI_URL="http://mock" AI_API_KEY="dummy" PYTHONPATH=. ./venv/bin/python -m pytest backend/providers -q`

## Context
*   **Depends on:** `backend.config` only. Not yet called by `InferenceEngine`: wiring is a later story.
*   **Flow:** the payload `InferenceEngine` builds after `_normalize_messages` (model without routing prefix, messages, optional parameters) goes in; a plain JSON-serializable dict comes out and the input is never mutated.
*   **Config:** `ANTHROPIC_DEFAULT_MAX_TOKENS` (max_tokens when the request has none) and `ANTHROPIC_DEFAULT_THINKING_BUDGET` (budget for older models), both in `backend/config.py`.

## Conventions
*   **Raise policy:** anything not representable raises `AnthropicRequestError` (a `ValueError`), with a message written for people: it names the field, message position, tool or mime type, and never holds keys or message bodies (a short field value such as a role or mime type may be named). Plain dicts are used instead of Pydantic (owner decision: the input is the engine's in-process payload, the output a provider body). A key set to None counts as absent. Unknown top-level keys raise, so a new pipeline parameter fails in tests; add it to the dropped set.
*   **Repairs (deterministic, pinned by fixtures):** without tool definitions in the request, historical tool calls and results are sent as text (the API rejects tool blocks without `tools`); unusable tool-call arguments become `{"raw_arguments": text}`; a missing, empty or repeated tool-call id gets `call_<n>`; a call no tool message answers gets an `is_error` tool_result; a tool message that answers no call becomes a text block; an unsupported image type (such as heic) becomes a text placeholder.
*   **Value adjustments:** blank text is never sent; tool-call ids are sanitized to letters, digits, underscore and hyphen (64 max); system messages are joined at the top (their position is not kept); tool_result blocks come first in a user message; empty tool content omits the content key; effort above high is lowered to high when thinking is off on the between-tools and adaptive families (always-on models keep it), and xhigh to high on the 4.6 models; signed thinking blocks of consecutive assistant messages are all sent first in the merged turn; an assistant message with only thinking blocks is dropped; `reasoning_effort` minimal becomes low; the thinking budget is raised to 1024 and capped below max_tokens.
*   **Dropped controls:** temperature, top_p, top_k, min_p, penalties, seed, stream_options, tool_call_parser, thinking_profile and skip_compression are never sent (sampling parameters are rejected by the newest models). Forced tool_choice and json_object response_format raise.
*   **Thinking:** chosen by explicit model-family id sets in the module (unknown ids send no thinking or effort; an explicit `reasoning_effort` for an unknown or budget-family model raises; `thinking_budget_tokens` is read only for the budget family; of `chat_template_kwargs` only `enable_thinking` is read, the rest is ignored). A stored tool call whose name is invalid raises when the request has tools (without tools the name is sent as text). Plain `reasoning_content` is never replayed. Signed blocks an assistant message carries under `anthropic_thinking` are sent unchanged, first in that turn; when absent, none are sent.
*   **Remote images:** http(s) image URLs are passed to Anthropic, which fetches them; this server does not.
