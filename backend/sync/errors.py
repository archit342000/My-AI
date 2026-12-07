"""Error bodies of the sync routes: `{"error": ..., "code": ...}` with the machine codes of `docs/sync.md`, "Errors"."""
from typing import Tuple

from flask import jsonify


class SyncRequestError(Exception):
    """A request the sync routes refuse: HTTP `status`, the contract's machine `code` and a short user-facing `message`."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def sync_error(status: int, code: str, message: str) -> Tuple:
    """The Flask response for a sync error: body `error` plus `code`, with this status."""
    return jsonify({"error": message, "code": code}), status


def payload_too_large() -> SyncRequestError:
    """The `413 payload_too_large` error of a push over its body or count limits."""
    return SyncRequestError(413, "payload_too_large", "The push is too large. Send less in one push.")
