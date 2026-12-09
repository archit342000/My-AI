# backend/auth
**Role:** Who is calling. Verifies the caller's identity, exposes the current user, and manages users.

## 📂 Files
| File | Purpose | Key Symbols |
| :--- | :--- | :--- |
| `providers.py` | Identity providers. `CloudflareAccessProvider` verifies the `Cf-Access-Jwt-Assertion` JWT (RS256, `aud`, `iss`, `exp`, `iat`, `email`; `verify_claims` is the shared verifier); `StaticProvider` is development only. | `get_provider`, `Identity` |
| `devices.py` | Device path for signed-in phones: token generation and hashing, the sign-in payload and its fragment, `authenticate_device` (Access service-token JWT plus a valid device token). The device user always has the `user` role. | `authenticate_device`, `is_device_request` |
| `router.py` | `/api/devices`: `POST /enroll` enrols a phone from the sign-in page (token shown once), `GET` lists (with `via`), `DELETE /<id>` signs a device out, `POST /me/signout` signs the calling device out (device path only); and `/device-signin` (the silent sign-in page, `/done`). Browser sessions only, except `/me/signout`. | `devices_bp`, `signin_bp` |
| `signin.py` | Email sign-in enrolment: the one-time `NonceStore`, `normalise_origin` (the Origin rule), and the fixed HTML pages (the silent sign-in page, error pages, done page) with their CSP (hashes computed from the inline script and style). | `nonces`, `render_signin`, `normalise_origin` |
| `context.py` | The current user (`{id, email, role}`) in a ContextVar, plus the admin-only route decorator. | `current_user`, `user_context`, `admin_required`, `forbid_non_admin` |
| `ownership.py` | Route owner checks: `require_chat_owner`, `require_workspace_owner`, `claim_chat` (create or refuse), `reject_foreign_chat` (refuse only an existing foreign chat, for routes that validate first), `owns_chat` (a boolean for non-route code such as the WebSocket), `file_for_chat` (a file only if its chat has the same owner as the caller's chat; for model tools) and `require_file_owner`. A foreign or missing id is a 404; no admin bypass; fails closed without a user. | `claim_chat`, `reject_foreign_chat` |
| `rate_limit.py` | Fixed-window limits kept in memory: `FixedWindowLimiter`, the `turn_limiter` (per minute), `search_limiter` (per day) and `device_auth_limiter` (failed device logins per minute), `device_enroll_limiter` (sign-in page loads and enrol posts per user) singletons, `is_exempt(user)` (admin, configurable), `check_search_limit(chat_id)` (keyed on the chat owner; returns the short `Error:` message or None; fails closed) and `SearchLimitReached`. Limits come from `RATE_LIMIT_TURNS_PER_MINUTE` (10), `RATE_LIMIT_SEARCHES_PER_DAY` (200) and `RATE_LIMIT_EXEMPT_ADMIN` (true) in `backend/config.py`; `RATE_LIMIT_DEVICE_AUTH_FAILURES_PER_MINUTE` (10); `RATE_LIMIT_DEVICE_ENROLL_PER_MINUTE` (10), `DEVICE_SIGNIN_NONCE_TTL_SECONDS` (300) and `DEVICE_SIGNIN_MAX_PENDING` (1000) for email sign-in (the enrol limit treats zero or less as unlimited; the pending cap is at least 1); zero or less is unlimited. | `turn_limiter`, `check_search_limit` |
| `cli.py` | `python -m backend.auth.cli add <email> [--role user\|admin] \| deactivate <email> \| list`. | `main` |

## ⚙️ Configuration (`backend/config.py`)
`AUTH_PROVIDER` (`cloudflare_access` default, or `static`), `CF_ACCESS_TEAM_DOMAIN` (for example `myteam.cloudflareaccess.com`), `CF_ACCESS_AUD` (the Access application AUD tag), `ADMIN_EMAIL` (seeded as the admin by `init_db()`), `AUTH_STATIC_EMAIL` (static provider; defaults to `ADMIN_EMAIL`). The app refuses to start when they are inconsistent.
Sign-in: `PUBLIC_BASE_URL` (an `https://host[:port]` origin; `http://` only for localhost; a bad value stops the app at start, as does a `DEVICE_ACCESS_CLAIM` with whitespace), `SYNC_ACCESS_CLIENT_ID` and the `SYNC_ACCESS_CLIENT_SECRET` secret; with any empty, the sign-in page and `POST /api/devices/enroll` answer `503 signin_not_configured`. `DEVICE_ACCESS_CLAIM` (default `common_name`) names the service-token JWT claim. `docker/docker-compose.yml` declares `SYNC_ACCESS_CLIENT_SECRET` as a Docker secret: create `secrets/SYNC_ACCESS_CLIENT_SECRET` (empty is fine until sign-in is used) before `compose up`.

## 🧩 Architectural Context
*   `app.py`'s `authenticate_request` hook calls the provider on every request, WebSocket upgrades included: no identity is 401, an unknown or inactive user is 403. `GET /api/me` returns `{id, email, role}`.
*   `backend/auth/__init__.py` re-exports nothing (import cycle with `backend.logging`); import from the submodules.
*   Keys rotate; the JWKS is cached for 5 minutes. A JWKS outage fails closed (401, logged as `auth_jwks_error`).
*   `ADMIN_EMAIL` is additive: `init_db()` promotes and re-activates that address on every start and never demotes others. After changing it, deactivate the old admin with the CLI (the CLI refuses to deactivate the current `ADMIN_EMAIL`).
*   `log_event` entries carry `user_id` while a request is handled (streamed bodies included, via `after_request` `bind_user_to_stream`). Threads and background tasks record null until they run inside `user_context`.
*   Device path: a request with `Authorization: Bearer mai_dev_...` behind `cloudflare_access` goes to `devices.authenticate_device` and never falls back to the browser path. The device acts as its user with the `user` role even for an admin account. Only failures are rate-limited (keyed by the verified claim value, or one shared key when there is none). Rules and rationale: `docs/standards/security.md`, Authentication. Device routes are browser-only, except a phone signing itself out.
*   Users live in the `users` table (`backend/database/wrapper/user_ops.py`).

## 🔎 Verifying the service-token claim
The claim set of a Cloudflare Access service-token JWT is not verified; `common_name` is expected, not confirmed. The owner's procedure (the `auth_rejected` event with `MissingServiceClaim` lists `claim_names`; then set `DEVICE_ACCESS_CLAIM`) is in `docs/cloudflare-access.md`, part 4.

## 🧪 Testing
*   `tests/test_rate_limit.py`, `tests/test_providers.py`, `tests/test_context.py`, `tests/test_cli.py`, `tests/test_devices.py`, `tests/test_router.py`, `tests/test_signin.py` (all under `backend/auth/tests/`); device auth through the app is in `tests/test_app.py`.
*   **Run Tests:** `EMBEDDING_URL="http://mock" AI_URL="http://mock" AI_API_KEY="dummy" PYTHONPATH=. ./venv/bin/python -m pytest backend/auth/`
