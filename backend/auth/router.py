"""
Device routes (`/api/devices`): enrol (email sign-in), list and sign out the caller's phones, and a phone's own sign-out;
and the email sign-in pages (`/device-signin`, `/done` and `/error`). Browser sessions only, except
`POST /api/devices/me/signout`, which is device-path only. The sign-in pages are server-rendered HTML (`docs/standards/api.md`).
"""
from flask import Blueprint, Response, g, jsonify, request

from backend import config
from backend.auth import access_token_cleanup, access_tokens, devices, rate_limit, signin
from backend.auth.context import current_user
from backend.database import db
from backend.logging import log_event
from backend.utils import read_json_object

devices_bp = Blueprint("devices", __name__)
signin_bp = Blueprint("device_signin", __name__)


@devices_bp.before_request
def forbid_devices():
    """A signed-in phone cannot enrol, list or sign out other devices (only a browser session can); it may sign itself out."""
    if request.endpoint == "devices.signout_device":
        return None
    if g.get("device") is not None:
        return jsonify({"error": "Forbidden"}), 403
    return None


signin_bp.before_request(forbid_devices)


def _html(body: str, status: int = 200, csp: str = signin.PAGE_CSP, retry_after: int | None = None) -> Response:
    """A sign-in page response with its security headers."""
    response = Response(body, status=status, headers=signin.page_headers(csp))
    if retry_after is not None:
        response.headers["Retry-After"] = str(retry_after)
    return response


def _enroll_limited(user: dict) -> int | None:
    """None when the user may make another sign-in request now (admins may when exempt), else the seconds to wait."""
    if rate_limit.is_exempt(user):
        return None
    allowed, retry_after = rate_limit.device_enroll_limiter.try_acquire(user["id"])
    if allowed:
        return None
    log_event("rate_limited", {"kind": "device_enroll"})
    return retry_after


@signin_bp.route("", methods=["GET"])
def signin_page():
    """The sign-in page for `?name=<device name>`: "Signing you in..." and a nonce its script posts at once. Never a payload."""
    name = devices.validate_device_name(request.args.get("name"))
    if name is None:
        return _html(signin.render_error("invalid_request"), 400)
    if not devices.signin_configured():
        return _html(signin.render_error("signin_not_configured"), 503)
    user = current_user()
    retry_after = _enroll_limited(user)
    if retry_after is not None:
        return _html(signin.render_error("rate_limited"), 429, retry_after=retry_after)
    return _html(signin.render_signin(signin.nonces.issue(user["id"], name)))


@signin_bp.route("/done", methods=["GET"])
def signin_done():
    """The page the phone's app intercepts. It is static and never reads the URL fragment."""
    return _html(signin.render_done(), csp=signin.DONE_CSP)


@signin_bp.route("/error", methods=["GET"])
def signin_error():
    """
    The error page for an enrol error the person should see (`signin.SHOWN_ENROL_ERRORS`), opened by the sign-in page's
    script; it hands `#error=<code>` to the app at once. Any other code gets the generic page and is never echoed.
    """
    code = request.args.get("code")
    if code not in signin.SHOWN_ENROL_ERRORS:
        return _html(signin.render_error("server_error"), 404)
    return _html(signin.render_error(code), 503)


@devices_bp.route("/enroll", methods=["POST"])
def enroll_device():
    """
    Enrol the phone whose sign-in page the user just loaded and return the sign-in payload and its fragment.

    The Origin must be this app's, the body a JSON object with the page's one-time nonce, and the device name is the one
    the nonce was issued for. Browser sessions only (the blueprint hook refuses the device path).
    """
    expected = signin.normalise_origin(config.PUBLIC_BASE_URL or request.host_url)
    if signin.normalise_origin(request.headers.get("Origin")) != expected or expected is None:
        return jsonify({"error": signin.BAD_ORIGIN_MESSAGE, "code": "bad_origin"}), 403
    data, err = read_json_object(extra={"code": "invalid_request"})
    if err:
        return err
    nonce = data.get("nonce")
    if not isinstance(nonce, str) or not nonce:
        return jsonify({"error": signin.INVALID_REQUEST_MESSAGE, "code": "invalid_request"}), 400
    user = current_user()
    retry_after = _enroll_limited(user)
    if retry_after is not None:
        response = jsonify({"error": "Too many requests; try again shortly.", "code": "rate_limited"})
        response.status_code = 429
        response.headers["Retry-After"] = str(retry_after)
        return response
    if not devices.signin_configured():
        return jsonify({"error": devices.NOT_CONFIGURED_MESSAGE, "code": "signin_not_configured"}), 503
    name = signin.nonces.consume(nonce, user["id"])
    if name is None:
        return jsonify({"error": signin.INVALID_NONCE_MESSAGE, "code": "invalid_nonce"}), 403
    try:
        _, payload = devices.enroll_device(user, name)
    except access_tokens.AccessTokenError:  # logged by the client; no device was stored
        return jsonify({"error": devices.NOT_ADDED_MESSAGE, "code": "device_not_added"}), 503
    return jsonify({**payload, "fragment": devices.encode_payload(payload)}), 201


@devices_bp.route("", methods=["GET"])
def list_devices():
    """The caller's devices, newest first. Never a token, hash or secret."""
    return jsonify(db.list_devices(current_user()["id"]))


@devices_bp.route("/<device_id>", methods=["DELETE"])
def revoke_device(device_id):
    """
    Sign out one of the caller's devices: its token is refused from the next request, then its Access service token is
    deleted at Cloudflare (a failure there is retried later and still answers 200). Doing it twice is fine.
    """
    outcome = db.revoke_device(current_user()["id"], device_id)
    if outcome == "not_found":
        return jsonify({"error": "Device not found"}), 404
    if outcome == "revoked":
        log_event("device_revoked", {"device_id": device_id, "by": "browser"})
        access_token_cleanup.delete_signed_out_token(device_id)
    return jsonify({"success": True})


@devices_bp.route("/me/signout", methods=["POST"])
def signout_device():
    """
    Sign out the calling device (device path only): its token is refused from the next request, then its Access service
    token is deleted at Cloudflare (a failure there is retried later and still answers 200).
    """
    device = g.get("device")
    if device is None:
        return jsonify({"error": "Forbidden"}), 403
    outcome = db.revoke_device(current_user()["id"], device["id"])
    if outcome == "not_found":
        return jsonify({"error": "Device not found"}), 404
    if outcome == "revoked":
        log_event("device_revoked", {"device_id": device["id"], "by": "device"})
        access_token_cleanup.delete_signed_out_token(device["id"])
    return jsonify({"success": True})
