"""
Device pairing routes (`/api/devices`): create, enrol, list and revoke the caller's paired phones; and the email sign-in
pages (`/device-signin`). Browser sessions only. The sign-in pages are server-rendered HTML (see `docs/standards/api.md`).
"""
from flask import Blueprint, Response, g, jsonify, request

from backend import config
from backend.auth import devices, rate_limit, signin
from backend.auth.context import current_user
from backend.database import db
from backend.logging import log_event
from backend.utils import read_json_object

devices_bp = Blueprint("devices", __name__)
signin_bp = Blueprint("device_signin", __name__)


@devices_bp.before_request
def forbid_devices():
    """A paired phone cannot pair, list or revoke devices: only a browser session can."""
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
    """The confirm page for `?name=<device name>`: the signed-in email, the name, Allow and Cancel. Never a payload."""
    name = devices.validate_device_name(request.args.get("name"))
    if name is None:
        return _html(signin.render_error("invalid_request"), 400)
    if not devices.pairing_configured():
        return _html(signin.render_error("pairing_not_configured"), 503)
    user = current_user()
    retry_after = _enroll_limited(user)
    if retry_after is not None:
        return _html(signin.render_error("rate_limited"), 429, retry_after=retry_after)
    return _html(signin.render_confirm(user["email"], name, signin.nonces.issue(user["id"], name)))


@signin_bp.route("/done", methods=["GET"])
def signin_done():
    """The page the phone's app intercepts. It is static and never reads the URL fragment."""
    return _html(signin.render_done(), csp=signin.DONE_CSP)


@devices_bp.route("/enroll", methods=["POST"])
def enroll_device():
    """
    Enrol the phone the user just confirmed on `/device-signin` and return the pairing payload, the link and the fragment.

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
    if not devices.pairing_configured():
        return jsonify({"error": devices.NOT_CONFIGURED_MESSAGE, "code": "pairing_not_configured"}), 503
    name = signin.nonces.consume(nonce, user["id"])
    if name is None:
        return jsonify({"error": signin.INVALID_NONCE_MESSAGE, "code": "invalid_nonce"}), 403
    _, payload = devices.enroll_device(user, name, "signin")
    link = devices.pairing_link(payload)
    return jsonify({**payload, "link": link, "fragment": devices.encode_payload(payload)}), 201


@devices_bp.route("", methods=["POST"])
def create_device():
    """Pair a new device: store the hash of a fresh token and return the pairing payload and link once."""
    data, err = read_json_object(extra={"code": "invalid_request"})
    if err:
        return err
    name = devices.validate_device_name(data.get("name"))
    if name is None:
        return jsonify({"error": f"name is required (1-{devices.MAX_NAME_LENGTH} characters)", "code": "invalid_request"}), 400
    if not devices.pairing_configured():
        return jsonify({"error": devices.NOT_CONFIGURED_MESSAGE, "code": "pairing_not_configured"}), 503
    _, payload = devices.enroll_device(current_user(), name, "pairing")
    return jsonify({**payload, "link": devices.pairing_link(payload)}), 201


@devices_bp.route("", methods=["GET"])
def list_devices():
    """The caller's devices, newest first. Never a token, hash or secret."""
    return jsonify(db.list_devices(current_user()["id"]))


@devices_bp.route("/<device_id>", methods=["DELETE"])
def revoke_device(device_id):
    """Revoke one of the caller's devices; its token is refused from the next request. Revoking twice is fine."""
    outcome = db.revoke_device(current_user()["id"], device_id)
    if outcome == "not_found":
        return jsonify({"error": "Device not found"}), 404
    if outcome == "revoked":
        log_event("device_revoked", {"device_id": device_id})
    return jsonify({"success": True})
