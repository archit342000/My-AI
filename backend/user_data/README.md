# backend/user_data
**Role:** A user's own settings (key to JSON value) and MCP server definitions (name, URL or command, args, enabled), never credentials: the rules, the `/api/user` routes and the one place that decides what a reader shows of a stored value. The behaviour, limits and sync rules are `docs/user-data.md`; this README states local facts only.

## Layout
| File | Purpose |
| :--- | :--- |
| `router.py` | `user_data_bp` (`/api/user`): settings `GET`/`PUT`/`DELETE`, MCP definitions `GET`/`POST`/`PATCH`/`DELETE`. Thin: reads the body with `read_json_object`, calls the database mixins and answers through `public.py`; fixed error messages, `413` for a body over twice `USER_SETTING_VALUE_MAX_BYTES`. |
| `validators.py` | Pure field and row rules (`validate_setting_key`, `validate_setting_value`, `validate_mcp_field`, `validate_mcp_row`); every failure is a `UserDataError` with a `reason`. Called by the routes, the mixins and the push appliers, so a value is valid everywhere or rejected everywhere. |
| `credentials.py` | Pure credential detection: `is_credential_name`, `url_has_credentials`, `scan_tokens` (the token-stream rule over `command` and `args`). |
| `public.py` | `public_setting` and `public_mcp`: the code every reader passes a stored `value` or `args` through; blanks, never repairs, never raises. |

## Context
- **Depends on:** `backend/config.py` (`USER_SETTING_VALUE_MAX_BYTES`, `USER_SETTINGS_MAX`, `USER_MCP_SERVERS_MAX`), `backend/database` (mixins `user_settings_ops.py`, `mcp_server_ops.py`; row writes in `sync_entity_tx.py`), `backend/utils.py`.
- **Used by:** `backend/sync/entities.py` (push appliers), `backend/sync/wire.py` (blanking on pull), `backend/mcp_client.py` `get_user_mcp_definitions` (a read of the caller's cleaned definitions; no connection, no use by any turn or tool).

## Conventions
- `__init__.py` stays empty: the database mixins import `validators`, so a package import of the router (and so `db`) would be an import cycle. `app.py` imports `backend.user_data.router`.
- Never call the raw getters (`list_mcp_servers`, `get_mcp_server`, `get_user_settings`) from new code: they return stored text. Read through `public_mcp` / `public_setting`. `backend/tests/test_mcp_client.py` fails on a stray caller.
- Test commands: `docs/standards/testing.md`.
