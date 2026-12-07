# backend/sync
**Role:** The server side of device sync: the routes under `/api/sync` that let a phone read what changed. The protocol is `docs/sync.md`; this README states local facts only.

## Layout
| File | Purpose |
| :--- | :--- |
| `router.py` | `sync_bp` (`/api/sync`): `GET /pull`. Thin: reads `cursor` and `limit`, answers with `build_pull_response`. Runs behind `authenticate_request`, so browser sessions and paired devices both reach it as their user. |
| `pull.py` | `parse_cursor`, `parse_limit`, `build_pull_response`: validates the query, makes one database call, orders the page (chat objects first, then the rest in seq order) and builds `next_cursor`. |
| `wire.py` | `WIRE_COLUMNS`: the only table of wire names and server columns (`docs/sync-entities.md`); `to_wire` and `stub`. A column not listed never reaches the wire. |
| `errors.py` | `SyncRequestError` and `sync_error`: error bodies `{"error", "code"}`. Reuse them for the other sync routes. |

## Context
- **Depends on:** `backend/database/wrapper/sync_ops.py` (the page read, all SQL), `backend/database/sync_log.py` (cursor format), `backend/config.py` (`SYNC_PULL_DEFAULT_LIMIT`, `SYNC_PULL_MAX_LIMIT`).
- **Flow:** a pull is one read snapshot: the user's newest log row per entity and ref after the cursor, then the current rows they name, tombstones included. A chat of a page's messages that is not itself on the page is added, so a page is self-contained. A log row without a row is a `purged` stub. Live temporary chats and their messages are skipped.

## Conventions
- The cursor is `<seq>.<check>` of the last log row sent (`"0"` from the start); the server keeps no cursor state. `seq` is global, so a cursor is valid for any user, and every query filters the caller's `user_id`: a client keeps one cursor per account and drops it when the account changes. A cursor from another database history is `409 cursor_invalid`.
- Add a field to the wire in `wire.py` and `docs/sync-entities.md` together; `tests/test_wire.py` compares them.
- `limit` below 1 (or not a whole number) is `400 invalid_request`; the contract only names the non-integer case. Settings and MCP definitions are pulled once their writers log them (not yet); message `attachments` carry no `sha256` until the blob story maps them.
- A JSON column that does not parse is a `500 server_error` (logged), never a masked value.
- Test commands: `docs/standards/testing.md`.
