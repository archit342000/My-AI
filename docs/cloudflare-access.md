# Cloudflare Access service tokens for phones

Owner's guide: let a signed-in phone through Cloudflare Access without a browser login. A phone needs two things, and the app refuses it
if either is missing: its own **service token** (Access lets the request in and signs a JWT) and a **device token** (the app learns which
user and device it is, `docs/sync-device.md`). The app creates one service token per phone at sign-in, through the Cloudflare API, and
accepts a device token only together with that phone's own service token. Rules and rationale: `docs/standards/security.md`,
Authentication. Checklist per release: `docs/deploy-sync.md`.

Status: Cloudflare documents that the `common_name` claim of a service-token JWT is the token's Client ID, which is what the app compares
(`DEVICE_ACCESS_CLAIM`, default `common_name`). It has not yet been checked live on this account; part 4 shows how. Until then, treat phone
sign-in as untested.

## 1. Create the API token the app uses

1. Cloudflare dashboard, My Profile (or Manage Account), API Tokens, Create Token, Create Custom Token.
2. Permissions: **Account**, **Access: Service Tokens**, **Edit** (Cloudflare calls it "Access: Service Tokens Write"). Nothing else.
3. Account Resources: include only the account that holds the My-AI Access application. Optionally limit client IP addresses to the server's.
4. Copy the token now; it is shown once. Note the **Account ID** (the account's overview page, 32 hexadecimal characters; it is not a secret).

The app uses the token only to create a phone's service token at sign-in (named `my-ai-device-<device id>`, no expiry) and to delete it when the phone signs out.
It never logs the token, a service-token secret or a Cloudflare response.

## 2. Add a Service Auth policy

1. Open the existing Access application that protects My-AI (the one whose AUD tag is `CF_ACCESS_AUD`).
2. Add a policy with the action **Service Auth** whose include rule is **Any Access Service Token**. Keep the existing human policy as it
   is. It replaces a policy that named one shared token; delete that policy and that token once no phone uses it.
3. Do **not** turn on the application option that reads the token from a single `Authorization` header: the phone sends its device
   token in `Authorization`, so the two would clash.

"Any Access Service Token" admits every service token of the account, not other people, so the "keep the Access policy owner-only" rule in
`docs/standards/security.md` still holds. The app then refuses a device token presented with any service token but that device's own
(`access_token_mismatch`), and every request also needs a device token (part 5).

## 3. Give the app the API token, the account and the public URL

| Setting | Where | Value |
|---------|-------|-------|
| `CF_ACCESS_API_TOKEN` | file `secrets/CF_ACCESS_API_TOKEN` (Docker secret) | the API token of part 1 |
| `CF_ACCOUNT_ID` | compose environment (shell or `docker/.env`) | the Account ID; it is not a secret |
| `PUBLIC_BASE_URL` | compose environment | the public origin, for example `https://myai.architanand.dev` (https; no path; `http` only for localhost) |
| `DEVICE_ACCESS_CLAIM` | compose environment | optional; the JWT claim that carries the service token's Client ID, default `common_name` (part 4) |

- Run these commands from the repository root. Write the secret file by pasting it into an editor: `umask 077; ${EDITOR:-nano} secrets/CF_ACCESS_API_TOKEN`.
  The container user must be able to read it (owner UID 1000, or `chmod 644`); otherwise the app falls back to the environment and sign-in answers `503`.
  Never put the token on a command line, in the compose file or in a chat.
- The file must exist before `docker compose up` (compose refuses to start without it; an empty file starts, and sign-in answers `503`). It is declared twice in
  `docker/docker-compose.yml`: in the `app` service's `secrets:` list and in the top-level `secrets:` block. A missing mount is
  silent (`get_secret` falls back to the environment) and shows only as `503 signin_not_configured` when a phone signs in.
- Environment values and secrets are read when the app starts. After any change run `docker compose -f docker/docker-compose.yml up -d app`
  (it recreates the container with the new values; a plain `restart` keeps the old ones).
- The app stops at start if `PUBLIC_BASE_URL` is not a valid origin, `CF_ACCOUNT_ID` is not 32 hexadecimal characters, the API token
  is not one run of printable ASCII characters (no spaces), or `DEVICE_ACCESS_CLAIM` contains whitespace.

## 4. Verify the claim and set `DEVICE_ACCESS_CLAIM`

The app finds the service token's Client ID in a claim of the JWT that Access signs. Check it with one sign-in of your own.

1. In the logged-in browser open `https://<host>/device-signin?name=claim-check`. The address bar ends at `/device-signin/done#<payload>`;
   base64url-decode the fragment and keep `access.client_id`, `access.client_secret` and `device.token` in a file only you can read.
2. Write the headers into a file (it keeps the secret out of the process list), then call the app with the real device token:
   ```bash
   H=$(mktemp); chmod 600 "$H"
   ${EDITOR:-nano} "$H"   # three lines: CF-Access-Client-Id: <client_id> / CF-Access-Client-Secret: <client_secret> / Authorization: Bearer <device.token>
   curl -is -H @"$H" https://<host>/api/me; rm -f "$H"
   ```
3. Read the answer and the newest events (`DATA_DIR` is `/app/backend/data` in the container):
   ```bash
   docker compose -f docker/docker-compose.yml exec app sh -c 'tail -n 5 /app/backend/data/logs/general/$(date +%Y%m%d)_events.jsonl'
   ```
   (`date` is in the container's timezone, `Asia/Kolkata`; use the file name of the day it shows if a log near midnight is missing.)
   - `200` with your user and role `user`: the claim carries the Client ID. This is the expected end state.
   - `auth_rejected` with `"reason": "MissingServiceClaim"` and `claim_names`: the JWT does not carry the claim the app looks for. Pick
     the claim whose value is the Client ID, set `DEVICE_ACCESS_CLAIM` to that **claim name** (not its value) as in part 3, recreate the
     container and repeat step 2.
   - `auth_device_rejected` with `access_token_mismatch`: the claim exists but does not hold the Client ID; choose another claim as above.
   - `429` with `Retry-After`: too many failed tries in a minute (`RATE_LIMIT_DEVICE_AUTH_FAILURES_PER_MINUTE`, default 10); wait and repeat.
   - No new event after three tries that did not get a `429`: the request did not reach the app. Cloudflare refused it (check the
     Service Auth policy and the two `CF-Access-Client-*` header names) or the app is not running.
   - `auth_device_rejected` with `invalid_access_jwt`: Access let the request in without a service-token JWT for this application
     (wrong AUD or issuer, or the policy does not cover the path).
   The log never holds claim values, only claim names.
4. The `CF_Authorization` cookie of a browser login holds the human's claims, not the token's. Do not copy a claim from it.
5. Sign `claim-check` out in Settings, Signed-in devices; the app deletes its service token (`my-ai-device-<its device id>`) in Cloudflare
   (Zero Trust, Access controls, Service credentials: check that it is gone). Record the claim names you saw and the claim name you set on the MA-154 ticket (the deployment check).

## 5. Sign a phone in

1. In the Android app, choose to sign in with your email. The app opens `/device-signin?name=<phone name>` in a WebView and you sign in through Access.
2. The page shows "Signing you in…" and enrols the phone at once (`docs/sync-device.md`, Email sign-in enrolment). The app creates the
   phone's own service token at Cloudflare, then the device; the payload carries the device token and that service token's Client ID and
   secret, so the phone needs nothing else. It reaches the app only in the URL fragment of the done page, which the app intercepts.
3. If the app reports `signin_not_configured`, one of `PUBLIC_BASE_URL`, `CF_ACCOUNT_ID` or the API token is empty (part 3). If it
   reports `device_not_added`, Cloudflare did not create the token (an outage, a timeout, or an API token without the permission of
   part 1); no device was added. Check the event `access_token_create_error` (it holds the HTTP status) and try again.
4. The `/device-signin` page must reach the browser unmodified: turn off Rocket Loader and auto-minify for the host (a rewritten script no longer matches the
   page's Content-Security-Policy hash and the page never signs in).
5. A signed-in phone acts as your user with the role `user`, even when your account is an admin. Admin pages stay in the browser.
   Listing and signing out other devices are browser-only; a phone gets `403` there, and may only sign itself out (`POST /api/devices/me/signout`).

## 6. Sign out and rotate

- **Sign out one phone** (lost or sold): Settings, Signed-in devices, Sign out, then Sign out in the row that asks. Its next request gets
  `403 device_revoked`; a response already streaming finishes. The phone can also sign itself out from the app. Either way the app then
  deletes the phone's service token `my-ai-device-<device id>` at Cloudflare (event `access_token_deleted`), so Access refuses the phone too.
- **If Cloudflare does not confirm the delete** (an outage, a timeout, an API token without the permission of part 1), the sign-out still
  succeeds and the device stays revoked. The token id waits in the table `access_token_deletions` (event `access_token_deletion_pending`
  with the attempt count, plus `access_token_delete_error` with the HTTP status) and the app tries again at start-up and every
  `ACCESS_TOKEN_DELETE_RETRY_SECONDS` (environment, default 300, at least 10) until Cloudflare confirms; a token already gone counts as
  deleted. One owner handles each pending token at a time (a lease in the database), so two processes or a restart never handle it twice.
  With `CF_ACCOUNT_ID` or the API token empty nothing is tried; at start the event `access_token_retry_not_configured` gives the count.
  A failing retry pass logs `access_token_retry_error`.
- Phones signed out before this release (or while it was not deployed) have no pending record: delete their `my-ai-device-<device id>`
  tokens by hand (the device id is in the row).
- **A phone's service token is exposed:** sign that phone out (above) and check in Cloudflare that its token is gone; then sign the phone in again,
  which creates a new token. No other phone is affected.
- **Rotate the API token:** create a new one as in part 1, put it in `secrets/CF_ACCESS_API_TOKEN`, recreate the app (part 3), then
  delete the old API token in Cloudflare. Signed-in phones keep working: their service tokens do not depend on the API token.
- **Tokens without a device:** a sign-in that failed half way (a Cloudflare timeout after the token was made, or a database error whose
  clean-up also failed) can leave a token named `my-ai-device-<id>` whose id is in no device row. The events `access_token_create_error`
  and `device_signin_cleanup_error` name it; nobody holds its secret, and the app refuses it for every device. Delete it in Cloudflare.

## 7. Troubleshooting

| Answer | Meaning | What to do |
|--------|---------|------------|
| Cloudflare page or `403` with no `code` and no event in the app log | Access refused the request | Check the Service Auth policy and the two `CF-Access-Client-*` headers; check the token still exists in Cloudflare |
| `401` | JWT, device token or service token invalid; the event `auth_device_rejected` has the reason | `invalid_access_jwt`, `missing_service_claim` (part 4), `malformed_device_token`, `unknown_device_token` (sign in again), `access_token_mismatch` (another device's service token, or the wrong claim: part 4), `no_access_token` (a device from before per-device tokens: sign in again) |
| `403` `device_revoked` | the device was signed out | Sign in again; the old token never works again |
| A signed-out phone still passes Access | its token's deletion is pending | Part 6: the events `access_token_deletion_pending` and `access_token_delete_error` say why; the app still refuses the device |
| `429` `Retry-After` | too many failed tries | Wait; valid and revoked devices are not counted |
| `503` `signin_not_configured` | sign-in needs all three settings | Part 3 |
| `503` `device_not_added` | Cloudflare did not create the phone's service token | Part 5, step 3 |
| `409` `cursor_invalid` on pull | the owner restored a backup | The phone starts a fresh pull itself (`docs/sync.md`, Change log and cursor) |
