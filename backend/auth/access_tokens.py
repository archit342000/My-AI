"""
Cloudflare Access service tokens through the Cloudflare API: one token per signed-in phone (`docs/cloudflare-access.md`).

`AccessTokenClient` creates and deletes account-level Access service tokens with an API token scoped to "Access: Service
Tokens Write". Each operation is one HTTP call with an explicit timeout, no redirects and no retry: a retried create after a
timeout could leave a second token nobody holds (`docs/standards/errors-and-logging.md` names this exception). Every failure
raises `AccessTokenError` with a fixed message, so callers fail closed. The API token, a token's client secret and response
bodies are never logged or put in an exception; only the token's Cloudflare id, its name, the HTTP status and the
exception class are.
"""
from dataclasses import dataclass, field
from typing import Optional
from urllib.parse import quote

import httpx

from backend import config
from backend.logging import log_event

API_BASE = "https://api.cloudflare.com/client/v4"
TIMEOUT = httpx.Timeout(4.0, connect=3.0)
TOKEN_NAME_PREFIX = "my-ai-device-"
# A phone keeps its token until it signs out: an expiring token would silently stop that phone at Access.
TOKEN_DURATION = "forever"


class AccessTokenError(Exception):
    """A Cloudflare Access token call failed. The message is fixed and never carries a secret or upstream text."""


@dataclass(frozen=True)
class ServiceToken:
    """A new Access service token: its Cloudflare `id` (for delete), `client_id` (not secret) and `client_secret`."""
    id: str
    client_id: str
    client_secret: str = field(repr=False)


def token_name(device_id: str) -> str:
    """The Cloudflare name of a device's token, `my-ai-device-<device id>`, so a sweep can match tokens to devices."""
    return TOKEN_NAME_PREFIX + device_id


def _cf_success(response: httpx.Response) -> Optional[dict]:
    """The `result` object of a successful Cloudflare envelope, or None for anything else. Never raises on bad JSON."""
    try:
        body = response.json()
    except ValueError:
        return None
    if not isinstance(body, dict) or body.get("success") is not True or not isinstance(body.get("result"), dict):
        return None
    return body["result"]


class AccessTokenClient:
    """Creates and deletes Access service tokens of one Cloudflare account. `transport` is for tests."""

    def __init__(self, account_id: str, api_token: str, base_url: str = API_BASE,
                 transport: Optional[httpx.BaseTransport] = None):
        self._url = f"{base_url}/accounts/{quote(account_id, safe='')}/access/service_tokens"
        self._headers = {"Authorization": f"Bearer {api_token}", "Content-Type": "application/json"}
        self._transport = transport

    def _send(self, method: str, url: str, json: Optional[dict] = None) -> httpx.Response:
        with httpx.Client(timeout=TIMEOUT, follow_redirects=False, transport=self._transport) as client:
            return client.request(method, url, headers=self._headers, json=json)

    def create(self, name: str) -> ServiceToken:
        """Create a non-expiring token named `name`. Raises `AccessTokenError` on any failure (nothing is retried)."""
        status = None
        try:
            response = self._send("POST", self._url, {"name": name, "duration": TOKEN_DURATION})
            status = response.status_code
            result = _cf_success(response) if response.is_success else None
            values = [result.get(key) if result else None for key in ("id", "client_id", "client_secret")]
            if not all(isinstance(v, str) and v for v in values):
                raise AccessTokenError("Cloudflare did not create the Access service token.")
        except (httpx.HTTPError, AccessTokenError) as e:
            log_event("access_token_create_error", {"name": name, "status": status, "error": type(e).__name__})
            raise AccessTokenError("Cloudflare did not create the Access service token.") from None
        token = ServiceToken(*values)
        log_event("access_token_created", {"access_token_id": token.id, "name": name})
        return token

    def delete(self, token_id: str) -> None:
        """Delete the token with Cloudflare id `token_id`; one that is already gone (`404`) counts as deleted."""
        status = None
        try:
            response = self._send("DELETE", f"{self._url}/{quote(token_id, safe='')}")
            status = response.status_code
            if status != 404 and (not response.is_success or _cf_success(response) is None):
                raise AccessTokenError("Cloudflare did not delete the Access service token.")
        except (httpx.HTTPError, AccessTokenError) as e:
            log_event("access_token_delete_error", {"access_token_id": token_id, "status": status, "error": type(e).__name__})
            raise AccessTokenError("Cloudflare did not delete the Access service token.") from None
        log_event("access_token_deleted", {"access_token_id": token_id, "already_gone": status == 404})


def get_client() -> AccessTokenClient:
    """A client for the configured account and API token, read from `config` at call time."""
    return AccessTokenClient(config.CF_ACCOUNT_ID, config.CF_ACCESS_API_TOKEN)
