"""Device pairing routes (`/api/devices`): create, list and revoke the caller's paired phones. Browser sessions only."""
from flask import Blueprint, g, jsonify

from backend.auth import devices
from backend.auth.context import current_user
from backend.database import db
from backend.logging import log_event
from backend.utils import read_json_object

devices_bp = Blueprint("devices", __name__)

MAX_NAME_LENGTH = 80
NOT_CONFIGURED_MESSAGE = ("Device pairing is not configured. Set PUBLIC_BASE_URL, SYNC_ACCESS_CLIENT_ID and the "
                          "SYNC_ACCESS_CLIENT_SECRET secret.")


def _encodable(text: str) -> bool:
    """False for text that cannot be stored as UTF-8 (a lone surrogate from a JSON escape)."""
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


@devices_bp.before_request
def forbid_devices():
    """A paired phone cannot pair, list or revoke devices: only a browser session can."""
    if g.get("device") is not None:
        return jsonify({"error": "Forbidden"}), 403
    return None


@devices_bp.route("", methods=["POST"])
def create_device():
    """Pair a new device: store the hash of a fresh token and return the pairing payload and link once."""
    data, err = read_json_object(extra={"code": "invalid_request"})
    if err:
        return err
    name = data.get("name")
    name = name.strip() if isinstance(name, str) else ""
    if not name or len(name) > MAX_NAME_LENGTH or not _encodable(name):
        return jsonify({"error": f"name is required (1-{MAX_NAME_LENGTH} characters)", "code": "invalid_request"}), 400
    if not devices.pairing_configured():
        return jsonify({"error": NOT_CONFIGURED_MESSAGE, "code": "pairing_not_configured"}), 503
    user = current_user()
    token = devices.generate_token()
    device = db.create_device(user["id"], name, devices.hash_token(token))
    log_event("device_paired", {"device_id": device["id"]})
    payload = devices.build_pairing_payload(device, token)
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
