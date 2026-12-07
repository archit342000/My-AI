# backend/sync
**Role:** The server side of device sync: the routes under `/api/sync` that let a phone read what changed (pull) and send what it did offline (push). The protocol is `docs/sync.md`; this README states local facts only.

## Layout
| File | Purpose |
| :--- | :--- |
| `router.py` | `sync_bp` (`/api/sync`): `GET /pull` and `POST /push`. Thin: pull reads `cursor` and `limit`; push checks the body size, reads the JSON and calls `handle_push` (`Idempotent-Replay: true` on a replay). Runs behind `authenticate_request`, so browser sessions and paired devices both reach it as their user. |
| `pull.py` | `parse_cursor`, `parse_limit`, `build_pull_response`: validates the query, makes one database call, orders the page (chat objects first, then the rest in seq order) and builds `next_cursor`. |
| `wire.py` | `WIRE_COLUMNS`: the only table of wire names and server columns (`docs/sync-entities.md`); `to_wire` and `stub`. A column not listed never reaches the wire. |
| `push.py` | `handle_push` (parse, replay check, delete blocks, then one transaction over the other blocks and entity items, response stored under the `push_id`); an entity list without an applier answers `rejected` / `not_supported`. |
| `entities.py` | `EntitySpec`, `make_applier`, `SPECS` and `ENTITY_APPLIERS` (built from `SPECS`, imported by `push.py`): the push appliers of settings, MCP definitions, skills, personas and memories (`docs/sync-content.md`). Skills and personas pass `_unique_name` as `before_write` (`name_conflict`). **To add an entity:** append one `EntitySpec` to `SPECS` and one `EntityTable` to `backend/database/sync_entity_tx.py` `TABLES`; a table that has a TEXT `id` key, a seconds `timestamp`, unique names or an exclusive flag sets the matching optional `EntityTable` field (`id_from_uuid`, `time_seconds`, `name_unique`, `exclusive_flag`). |
| `push_parse.py` | `parse_push`, `canonical_hash`: envelope errors raise, a bad chat block is marked `rejected` with its code; `META_FIELDS` is the LWW chat field list. |
| `forks.py` | `plan_block`: the whole decision table of `docs/sync.md` (created, appended, forked, rejected, ...) as a pure function over the block and the chat state. |
| `lww.py` | `merge_fields`: per-field last-writer-wins with the `at` clamp; reused by the entity stories. |
| `server_hooks.py` | The two reaches into the server: `delete_chat_fully` (the web delete path) and `turn_running`. |
| `blobs.py` | Content-addressed attachment storage per owner (`BLOB_STORAGE_PATH/<user_id>/<sha[0:2]>/<sha>`). `store_blob` is the only writer: it streams, hashes and bounds the body (`SYNC_BLOB_MAX_BYTES`), replaces atomically and reports whether the owner's row was new. |
| `blobs_router.py` | `PUT`, `GET` and `HEAD /api/sync/blobs/<sha256>` (`blobs_bp`, registered in `app.py`). Owner-scoped: an unknown, malformed or another user's hash is `404` with one body; no role bypass. Downloads are forced (`attachment`, `nosniff`, sandbox CSP). |
| `errors.py` | `SyncRequestError` and `sync_error`: error bodies `{"error", "code"}`. Reuse them for the other sync routes. |

## Context
- **Depends on:** `backend/database/wrapper/sync_ops.py` (the page read, all SQL), `backend/database/sync_log.py` (cursor format), `backend/database/sync_push_tx.py` and `wrapper/sync_push_ops.py` (the push transaction), `backend/database/wrapper/blob_ops.py` (the `attachment_blobs` table), `backend/config.py` (`BLOB_STORAGE_PATH`, `SYNC_BLOB_MAX_BYTES`, `SYNC_PULL_*`, `SYNC_PUSH_*`, `SYNC_MESSAGE_MAX_BYTES`, `SYNC_CLOCK_SKEW_MS`), `backend/database/sync_entity_tx.py` (entity item writes) and `backend/user_data/` (the field and credential rules the appliers call).
- **Push:** decisions live in `forks.py` (no database), SQL only in `backend/database/sync_push_tx.py` (`PushTransaction`: `BEGIN IMMEDIATE`, so pushes serialise on SQLite's one writer and every block is decided against the state the previous one left). `deleted` blocks run first through `server_hooks.delete_chat_fully` outside that transaction and are idempotent. A running turn on the chat makes a block fork. `forks.py`, `lww.py` and `push_parse.py` do no database access (they may import `uuid7` helpers); `entities.py` decides per item and writes through `sync_entity_tx`; the database layer must not import `backend.sync` at module level.
- **Flow:** a pull is one read snapshot: the user's newest log row per entity and ref after the cursor, then the current rows they name, tombstones included. A chat of a page's messages that is not itself on the page is added, so a page is self-contained. A log row without a row is a `purged` stub. Live temporary chats and their messages are skipped.

## Conventions
- The cursor is `<seq>.<check>` of the last log row sent (`"0"` from the start); the server keeps no cursor state. `seq` is global, so a cursor is valid for any user, and every query filters the caller's `user_id`: a client keeps one cursor per account and drops it when the account changes. A cursor from another database history is `409 cursor_invalid`.
- Add a field to the wire in `wire.py` and `docs/sync-entities.md` together; `tests/test_wire.py` compares them.
- `limit` below 1 (or not a whole number) is `400 invalid_request`; the contract only names the non-integer case. Settings and MCP definitions are pulled like any entity (their writers, web and push, log them); message `attachments` carry no `sha256` until the blob story maps them.
- A JSON column that does not parse is a `500 server_error` (logged), never a masked value. The exception is settings and MCP definitions: `wire.SANITIZERS` blank a stored field that breaks the credential rules or does not parse (logged as `user_data_sanitized_error`), so one corrupt row cannot stop a user's sync (`docs/user-data.md`).
- Blobs are never shared across users (a global dedupe would be an existence oracle). Blobs are not deleted with messages and there is no quota yet. `backend/files/blob_link.py` links web-uploaded files to blobs at send time.
- Test commands: `docs/standards/testing.md`.
