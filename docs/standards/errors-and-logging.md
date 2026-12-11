# Errors and logging

## Errors

- Raise specific exceptions (`ValueError`, `CircuitOpenError`, a project exception); avoid bare `Exception` in new code.
- Two logged degradations are allowed: `backend/files/blob_link.py` catches a failed link of a web-uploaded file to a sync blob, logs `sync_blob_link_error` and sends the message without `sha256`, because a chat turn must not fail for a sync convenience; and `backend/auth/access_token_cleanup.py` catches a failed Access token delete after a sign-out (the client logs it), keeps the token id for the retry and still answers the sign-out, because the device is already revoked.
- Catch only what you can handle at that layer. Otherwise log with context and re-raise. Never `except: pass`, and never return
  `None` or `[]` to hide a failure.
- External calls (LLM, embeddings, search, browsing) use `backend/error_handling.py`: retries with jitter and a circuit breaker (two named exceptions: the admin provider probe, one call per list page, and the Cloudflare Access service-token create and delete of `backend/auth/access_tokens.py`, one call each, because a retried create after a timeout could leave a second token nobody holds; both have no retry or breaker and fail closed). A sign-out's failed delete is not retried inside the call either: `backend/auth/access_token_cleanup.py` makes a new single call later, which is safe because a repeated delete only gets `404`. A parse failure of a provider body logs only the exception class, never `error_detail` of the exception (it can quote the input).
  Callers must handle `CircuitOpenError`.
- Routes convert failures into the error body and status codes in `docs/standards/api.md`. Streams send `data: {"error": ...}` and end.
- Tools return text beginning `Error`/`Failed` for expected failures so the agent can recover (`docs/tools.md`).
- User-facing messages are short and actionable. Internal detail goes to logs. Applies to route error bodies, stream errors, retry notices,
  status events and a failed file run:
  - one or two short sentences: say what happened, then what to do ("Could not save the file. Try again.");
  - never an exception's text, an id, a code, a path or a stack trace; send a fixed message and `log_event(..., {"error": f"{type(e).__name__}: {e}"})`;
  - one "…" character, never three dots;
  - an exception that carries the project's own wording for people may be shown as written; it has its own class (`PathRuleError` in `backend/file_system/utils.py` for path rules, `ProviderError` in `backend/error_handling.py` for model-provider failures: fixed sentences that name the provider and never carry a key or upstream text; it also carries the no-model sentence and the missing-model sentence, which names the model the person picked, the one exception to "no ids" in user text), and only that class is passed through, never every `ValueError`;
  - the detail in `log_event` is `error_detail(e)` (`backend.logging`): type and message, cut to 300 characters;
  - tool results the model reads keep a leading `Error`/`failed` word, and new or changed ones carry no exception text either (the older file-system, preferences, git and clipboard tools still do and are being brought in line);
  - status texts that code compares against stored rows (the research resume markers, `EVENT_SYNTHESIS_START` and the literal `Synthesizing final report sections...` in `research_agent/agent.py`) keep their exact text so older runs still resume.

## Logging

Use `backend/logging` only; no `print()` outside `scripts/` CLIs.

| Function | Use for | Written to |
|----------|---------|------------|
| `log_event(event_type, data)` | System events, state changes, handled errors | `logs/general/<date>_events.jsonl` |
| `log_llm_call(...)` | Every LLM request and full response | `logs/llm_calls/` + `network_index.jsonl` |
| `log_tool_call(...)` | Every tool dispatch and result | `logs/tool_calls/` + `network_index.jsonl` |
| `log_embedding_call(...)` | Embedding requests | `logs/tool_calls/` |
| `logging.getLogger(__name__)` | Diagnostics for developers | `logs/app.log` and stdout |

Conventions:

- `event_type` is `snake_case`, shaped `<component>_<event>` (`turn_handler_start`, `rag_collection_dropped`). Errors end in `_error`.
- `data` is a flat, JSON-serializable dict with ids (`chat_id`, `message_id`) and an `error` string where relevant.
- Never log secrets, tokens or raw uploaded documents. Truncate base64 and other large blobs before logging.
- Log at boundaries (start/end of a turn, each external call, each failure), not inside tight loops.
- The Logs page (`/logs`) reads these files through `/api/logs`; keep file names and formats stable.
- Logs are not backed up and may be deleted (`docs/data.md`).
