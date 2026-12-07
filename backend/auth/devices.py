"""Device authentication: a paired phone acts as its user through a Cloudflare Access service token plus a device token."""
import base64
import hashlib
import json
import re
import secrets
import time
from dataclasses import dataclass
from typing import Mapping, Optional

from backend import config
from backend.auth import rate_limit
from backend.auth.providers import BASE_CLAIMS, CloudflareAccessProvider, IdentityProvider
from backend.database import db
from backend.logging import log_event

TOKEN_PREFIX = "mai_dev_"
TOKEN_RE = re.compile(r"mai_dev_[A-Za-z0-9_-]{43}")
PAIRING_LINK_PREFIX = "myai://pair?p="
PAYLOAD_VERSION = 1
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


def build_pairing_payload(device: dict, token: str) -> dict:
    """The pairing payload of `docs/sync-device.md` for a newly created device."""
    return {
        "v": PAYLOAD_VERSION,
        "base_url": config.PUBLIC_BASE_URL,
        "access": {"client_id": config.SYNC_ACCESS_CLIENT_ID, "client_secret": config.SYNC_ACCESS_CLIENT_SECRET},
        "device": {"id": device["id"], "token": token},
        "name": device["name"],
    }


def pairing_link(payload: dict) -> str:
    """`myai://pair?p=` plus the unpadded base64url of the compact UTF-8 payload JSON."""
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return PAIRING_LINK_PREFIX + base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def pairing_configured() -> bool:
    """True when the public URL and the Access service token are all configured."""
    return bool(config.PUBLIC_BASE_URL and config.SYNC_ACCESS_CLIENT_ID and config.SYNC_ACCESS_CLIENT_SECRET)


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
    Authenticate a device request: a valid Access service-token JWT and a valid, unrevoked device token, both required.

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
    if row["revoked_at"] is not None:
        log_event("auth_device_rejected", {"reason": "revoked"})
        return DeviceAuthOutcome(status=403, body={"error": "Forbidden", "code": "device_revoked"})
    if not row["user"]["is_active"]:
        log_event("auth_device_rejected", {"reason": "inactive_user"})
        return DeviceAuthOutcome(status=403, body={"error": "Forbidden"})
    db.touch_device(row["id"], int(time.time() * 1000) if now_ms is None else now_ms)
    user = {"id": row["user"]["id"], "email": row["user"]["email"], "role": DEVICE_ROLE}
    return DeviceAuthOutcome(user=user, device={"id": row["id"], "name": row["name"]})
