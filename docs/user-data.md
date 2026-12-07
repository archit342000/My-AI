# Per-user settings and MCP server definitions

What each user keeps on the server beside their chats: free-form **settings** (key to JSON value) and **MCP server definitions** (a name and
where to reach a server). Both sync with the phone (`docs/sync.md`, wire fields in `docs/sync-entities.md`) and are edited on the web under
`/api/user`. Neither ever holds a credential: MCP credentials live on the device. Tables: `user_settings`, `mcp_servers` (`docs/data.md`).
Instance-wide settings (`system_settings`, admin only) are a different thing and are not touched.

## Fields

| Entity | Field | Rule |
|--------|-------|------|
| setting | `key` | `[a-z][a-z0-9_.-]{0,63}`, not a credential name; per user |
| setting | `value` | any JSON value, serialised at most `USER_SETTING_VALUE_MAX_BYTES` (65536), nested at most 8 deep, no credential-named object key anywhere (lists included) |
| mcp_server | `name` | required, 1-100 characters after trimming; not unique |
| mcp_server | `url` | null or an `http`/`https` URL, at most 2048 characters, with a host, no user-info, no credential-named query or fragment parameter |
| mcp_server | `command` | null or at most 1024 characters, no credential token (below) |
| mcp_server | `args` | list of at most 50 strings of at most 1024 characters, no credential token; default `[]` |
| mcp_server | `enabled` | boolean, default true |

A definition needs at least one of `url` and `command` (both are allowed; readers prefer `url`). An unknown field is rejected. Limits per user:
`USER_SETTINGS_MAX` (500) live settings and `USER_MCP_SERVERS_MAX` (50) live definitions; a write over a cap is refused, an update and a delete still work.

## Credentials

A credential is recognised **by name, not by value**. `is_credential_name` splits a name on non-alphanumerics and camel-case boundaries and refuses a
segment `token`, `secret`, `password`, `passwd`, `pwd`, `authorization`, `bearer`, `cookie`, `credential`, `apikey`, `header`, `env` (and the plurals `secrets`, `passwords`, `cookies`, `apikeys`, `headers`; `tokens` is not refused: `max_tokens` is fine), or an
adjacent `api key`, `private key`, `access key`, `auth token` (`max_tokens` and `author` pass; `token_limit` and `default_env` are refused, a documented false
positive: pick another name). A name that ends in a credential word (`password`, `passwd`, `secret`, `apikey`, `token`, `secretkey`, `accesskey`, `privatekey`, `passkey` or a plural) is refused even as one word (`PGPASSWORD`); strict names also refuse ordinary flags such as `--auth` and `--sort-key` (a documented false positive); in a flag or `NAME=value` of a `command` or `args`, `env` does not count (`NODE_ENV=production` is fine; a token starting `PWD=` is the shell variable and is exempt whatever its value, `MYSQL_PWD=` and `--pwd` are credentials). Where the name is a URL parameter, a flag or a header name, a bare `key`, `auth`, `sig` or `signature` also counts.

- **Setting:** a credential-named key, or a credential-named object key inside the value.
- **MCP definition:** a credential-named field (`headers`, `env`, `api_key`, ...) is `credential`, any other unknown field is `unknown_field`; a URL with user-info or a credential-named
  parameter (`;` separates like `&`, names are percent-decoded); and the **token-stream rule**: the tokens of `command` followed by those of every arg (quotes removed, split on whitespace)
  are checked as one stream, so `"--token abc"` as one element is caught like two. A hit is a flag with a credential name (`--token`, `--api-key=abc`), `NAME=value` with one,
  a header-style `Name: value` with one, `Authorization:` and `Bearer`. The rule runs on the merged row whenever `command` or `args` is written, so a credential split across the
  two fields is refused.

Known limits: the fixed length, count and depth limits above are format rules, not deployment config (`validators.py`); a device `at` is compared with the server-clock `deleted_at` when it decides a setting revival, so a device clock more than a few minutes off can revive a key it should not or have an edit ignored (the same skew rule as every `at`, clamped to `SYNC_CLOCK_SKEW_MS`); a secret in free text (a string value, an arbitrary arg, a bare query value, a URL path such as `/sse/<secret>`) is not detectable; a secret stored as the value of an object key
that is not a credential name is not either. A stored `command` is inert metadata: nothing connects to a user-registered server or fetches its URL. A later use must add an allowlist for commands and the SSRF check
(`docs/standards/security.md`).

**Stripped on read.** Every reader shows the stored text of `value` and `args` only through `backend/user_data/public.py`, which parses it, blanks and never repairs: a field that breaks its write rule or has the wrong type reads
empty (`url` and `command` null, `args` `[]`, `name` `""` with `enabled` false), the stream rule is re-run over `command` and `args` together and a hit empties both, and a setting whose key or value breaks
the rules (or does not parse) reads as null, whole, never with a key removed. Every reader goes through it: the REST routes (a blank setting is left out of the list), pull (`wire.SANITIZERS`, the value is sent as null) and
`mcp_client.get_user_mcp_definitions`. Each blanking logs `user_data_sanitized_error` with the table, an MCP row's uuid and a reason word, never stored text. So the guarantee does not depend on every writer
(a restore, a hand edit or an older release can leave a row that the rules would refuse). A test fails when a module other than the routes, `mcp_client.py` and the database mixins calls the raw getters.

## REST (`/api/user`, `backend/user_data/router.py`)

| Route | Body | Answer |
|-------|------|--------|
| `GET /settings` | | `{"settings": {key: value}}` |
| `PUT /settings/<key>` | `{"value": ...}` | `{"key", "value"}`; a deleted key is brought back |
| `DELETE /settings/<key>` | | `{"success": true}`, `404` when not live |
| `GET /mcp-servers` | | `{"servers": [{uuid, name, url, command, args, enabled}]}` |
| `POST /mcp-servers` | the fields (server-made UUIDv7 `uuid`) | the definition |
| `PATCH /mcp-servers/<uuid>` | any fields | the definition; `404` for an unknown, deleted or foreign uuid |
| `DELETE /mcp-servers/<uuid>` | | `{"success": true}` |

A credential field or value is `400` "Credentials cannot be stored here."; other invalid input `400` with a fixed message; a body over twice `USER_SETTING_VALUE_MAX_BYTES` is `413` (a chunked body without `Content-Length` is read first, up to the app-wide `MAX_CONTENT_LENGTH`).
Bodies are read with `read_json_object` and checked by the pure functions in `backend/user_data/validators.py`, the same ones the push appliers call (the repo's request routes use hand checks, not
Pydantic, and a pushed item has no Pydantic layer: one rule set for both paths). A device request records its id on the change-log rows.

## Sync behaviour

All row writes, web and push, go through `backend/database/sync_entity_tx.py`, so both produce the same rows. In `docs/sync.md` terms:

- **Per-field last-writer-wins.** A device field wins when its clamped `at` is greater than the stored stamp (`field_ts`); a tie keeps the server value. A web edit stamps `max(now, stored + 1)`, so it beats
  every earlier write and a later device write with an older `at` loses. "By rev" in the story wording means this: `rev` is the version counter, the stamps decide fields.
- **`rev` and the log move only when a stored value changes** (or the row is created, revived or deleted): a write of an equal value moves the field stamp only. This is narrower than contract 3 and 4
  ("+1 on every accepted write"), as for chat metadata.
- **Item whose fields all lose** is `accepted` with the server's current `rev`; the device sees the winner through pull.
- **Delete wins** whatever its `at`. A deleted MCP definition is terminal: a later item is `ignored` with `entity_deleted`. A deleted unknown or already deleted item is `tombstoned`, nothing written.
- **A setting is revivable** (its identity is its key): a web write always, a device write when its clamped `at` is greater than the tombstone's `deleted_at` (else `ignored`, `entity_deleted`). The revived row keeps none of the
  old value or stamps, gets `rev + 1`, `deleted_at` null and one log row.
- **Rejected items** (`outcome` `rejected`, with `code`): `invalid_request` for a bad identity, `fields` plus `delete` (or neither), an unknown, wrong-typed or credential field, a rule violation or a creation over a cap;
  `field_too_large` for a value over a limit; `uuid_conflict` for an MCP uuid owned by another user. Nothing of a rejected item is written and the other items apply. A database error rolls the whole push back.
- **Adding an entity** (skills, personas, memories): one `EntitySpec` appended to `SPECS` in `backend/sync/entities.py` and one `EntityTable` in `sync_entity_tx.TABLES`; the registry `ENTITY_APPLIERS` is built from `SPECS`.
