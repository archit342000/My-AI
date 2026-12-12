"""Device authentication: a signed-in phone acts as its user through a Cloudflare Access service token plus a device token."""
import base64
import hashlib
import json
import re
import secrets
import time
from dataclasses import dataclass
from typing import Mapping, Optional

from backend import config
from backend.auth import access_tokens, rate_limit
from backend.auth.providers import BASE_CLAIMS, CloudflareAccessProvider, IdentityProvider
from backend.database import db
from backend.database.uuid7 import new_uuid7
from backend.logging import log_event

TOKEN_PREFIX = "mai_dev_"
TOKEN_RE = re.compile(r"mai_dev_[A-Za-z0-9_-]{43}")
PAYLOAD_VERSION = 1
MAX_NAME_LENGTH = 80
NOT_CONFIGURED_MESSAGE = ("Device sign-in is not configured. Set PUBLIC_BASE_URL, CF_ACCOUNT_ID and the "
                          "CF_ACCESS_API_TOKEN secret.")
# The phone's Access service token could not be made (`503 device_not_added`); it never names Cloudflare.
NOT_ADDED_MESSAGE = "This phone could not be added just now. Try again in a minute."
# Devices act as an ordinary user whatever their account's role: admin work stays browser-only.
DEVICE_ROLE = "user"
# The one shared limiter key for failures that have no verified service-token claim value (bounded, never client-chosen).
UNVERIFIED_KEY = "unverified"


@dataclass(frozen=True)
class DeviceAuthOutcome:
    """The result of `authenticate_device`: a `user` and `device` on success, else an HTTP `status` and `body`."""
    status: int = 200
    body: Optional[dict] = None
    retry_after: Optional[int] = None
    user: Optional[dict] = None
    device: Optional[dict] = None


def generate_token() -> str:
    """A new device token: `mai_dev_` plus 43 base64url characters (32 random bytes)."""
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """The sha256 hex of a device token, the only form that is stored."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def is_device_request(provider: IdentityProvider, headers: Mapping[str, str]) -> bool:
    """True when the request takes the device path: behind Cloudflare Access with `Authorization: Bearer mai_dev_...`."""
    if not isinstance(provider, CloudflareAccessProvider):
        return False
    return (_bearer_token(headers) or "").startswith(TOKEN_PREFIX)


def _bearer_token(headers: Mapping[str, str]) -> Optional[str]:
    """The token of an `Authorization: Bearer <token>` header (scheme case-insensitive), or None."""
    scheme, _, rest = (headers.get("Authorization") or "").strip().partition(" ")
    return rest.strip() if scheme.lower() == "bearer" else None


def build_signin_payload(device: dict, token: str, access: access_tokens.ServiceToken) -> dict:
    """The sign-in payload of `docs/sync-device.md` for a newly created device and its own Access service token."""
    return {
        "v": PAYLOAD_VERSION,
        "base_url": config.PUBLIC_BASE_URL,
        "access": {"client_id": access.client_id, "client_secret": access.client_secret},
        "device": {"id": device["id"], "token": token},
        "name": device["name"],
    }


def encode_payload(payload: dict) -> str:
    """The unpadded base64url of the compact UTF-8 payload JSON: the sign-in fragment."""
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def validate_device_name(raw: object) -> Optional[str]:
    """The trimmed device name, or None when it is not a string of 1 to `MAX_NAME_LENGTH` characters storable as UTF-8."""
    name = raw.strip() if isinstance(raw, str) else ""
    if not name or len(name) > MAX_NAME_LENGTH:
        return None
    try:
        name.encode("utf-8")  # a lone surrogate from a JSON escape cannot be stored
    except UnicodeEncodeError:
        return None
    return name


def enroll_device(user: dict, name: str) -> tuple[dict, dict]:
    """
    Create a device for `user` (the one creation path: email sign-in) with its own Access service token; log `device_signed_in`.

    `name` must already be validated and sign-in configured. The token is made first, named after the new device id, and
    no database transaction is open during that call. If Cloudflare fails, `access_tokens.AccessTokenError` is raised and
    nothing is stored. If the row cannot be written, the token is deleted (a failed delete is logged, never raised) and the
    row error is re-raised. Returns `(device, payload)`: the public device row and the sign-in payload, the only place the
    new device token and the token's secret leave the server. Neither is logged.
    """
    device_id = new_uuid7()
    client = access_tokens.get_client()
    access = client.create(access_tokens.token_name(device_id))
    token = generate_token()
    try:
        device = db.create_device(user["id"], name, hash_token(token), device_id=device_id,
                                  access_token_id=access.id, access_client_id=access.client_id)
    except Exception:
        try:
            client.delete(access.id)
        except access_tokens.AccessTokenError:  # the row error below is the one to report; this names the leftover token
            log_event("device_signin_cleanup_error", {"device_id": device_id, "access_token_id": access.id})
        raise
    log_event("device_signed_in", {"device_id": device["id"], "via": "signin"})
    return device, build_signin_payload(device, token, access)


def signin_configured() -> bool:
    """True when the public URL, the Cloudflare account id and the API token that makes Access tokens are all set."""
    return bool(config.PUBLIC_BASE_URL and config.CF_ACCOUNT_ID and config.CF_ACCESS_API_TOKEN)


def _refuse(reason: str, key: str) -> DeviceAuthOutcome:
    """A 401, or a 429 with the retry time when counting this failure puts `key` over the limit. Logs the reason only."""
    log_event("auth_device_rejected", {"reason": reason})
    allowed, retry_after = rate_limit.device_auth_limiter.try_acquire(key)
    if not allowed:
        log_event("rate_limited", {"kind": "device_auth"})
        return DeviceAuthOutcome(status=429, body={"error": "Too many requests; try again shortly."}, retry_after=retry_after)
    return DeviceAuthOutcome(status=401, body={"error": "Unauthorized"})


def authenticate_device(provider: CloudflareAccessProvider, headers: Mapping[str, str],
                        now_ms: Optional[int] = None) -> DeviceAuthOutcome:
    """
    Authenticate a device request: a valid Access service-token JWT, a valid, unrevoked device token, and the JWT's
    service-token claim equal to the Client ID stored for that device (its own token), all required.

    Only failures count against `rate_limit.device_auth_limiter` (keyed by the verified service-token claim, or one
    shared key when there is none); a valid or a revoked device never consults it. A `429` is a status signal for a
    failing caller, not a throttle on the work done. Nothing is cached, so a
    revocation applies to the next request. The returned user always has the ordinary `user` role.
    """
    claims = provider.verify_claims(headers, BASE_CLAIMS)
    if claims is None:
        return _refuse("invalid_access_jwt", UNVERIFIED_KEY)
    subject = claims.get(config.DEVICE_ACCESS_CLAIM)
    if not isinstance(subject, str) or not subject.strip():
        log_event("auth_rejected", {"reason": "MissingServiceClaim", "claim_names": sorted(claims)})
        return _refuse("missing_service_claim", UNVERIFIED_KEY)
    token = _bearer_token(headers) or ""
    if not TOKEN_RE.fullmatch(token):
        return _refuse("malformed_device_token", subject)
    row = db.get_device_with_user(hash_token(token))
    if row is None:
        return _refuse("unknown_device_token", subject)
    # The device token works only with the device's own service token: "Any Access Service Token" lets every token of
    # the account through Access, so the claim must be the Client ID stored at sign-in. Logged by reason, never the value.
    if not row["access_client_id"]:
        return _refuse("no_access_token", subject)
    if not secrets.compare_digest(subject.encode("utf-8"), row["access_client_id"].encode("utf-8")):
        return _refuse("access_token_mismatch", subject)
    if row["revoked_at"] is not None:
        log_event("auth_device_rejected", {"reason": "revoked"})
        return DeviceAuthOutcome(status=403, body={"error": "Forbidden", "code": "device_revoked"})
    if not row["user"]["is_active"]:
        log_event("auth_device_rejected", {"reason": "inactive_user"})
        return DeviceAuthOutcome(status=403, body={"error": "Forbidden"})
    db.touch_device(row["id"], int(time.time() * 1000) if now_ms is None else now_ms)
    user = {"id": row["user"]["id"], "email": row["user"]["email"], "role": DEVICE_ROLE}
    return DeviceAuthOutcome(user=user, device={"id": row["id"], "name": row["name"]})
