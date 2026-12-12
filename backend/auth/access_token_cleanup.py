"""
Deletion of a signed-out phone's Cloudflare Access service token, and the retry of deletions Cloudflare did not confirm.

Signing a device out records its token id in `access_token_deletions` in the same transaction as the revoke
(`DeviceOpsMixin.revoke_device`). `delete_signed_out_token` then deletes the token at once; if Cloudflare fails or times out,
the record stays and `retry_pending_deletions` tries again at start-up and every `ACCESS_TOKEN_DELETE_RETRY_SECONDS`, until
Cloudflare confirms (a token already gone, `404`, counts as deleted). Each record has one owner at a time: it is claimed in
the database with a lease (`LEASE_MS`), so two threads, two processes or a restart never handle it together.

Each attempt is still one `AccessTokenClient.delete` call with no retry inside it (`docs/standards/errors-and-logging.md`);
the retry here is a stored record tried again later, which is safe because a repeated delete only gets `404`. Only device
ids, Cloudflare token ids (not secret), attempt counts and error details are logged, never the API token or a secret.
"""
import threading
import time
from typing import Optional

from backend import config
from backend.auth import access_tokens
from backend.database import db
from backend.logging import error_detail, log_event

# How long a claim holds a record: far longer than one Cloudflare call can take (connect 3 s, then 4 s per phase).
LEASE_MS = 120_000
# Records handled by one retry pass at most; the rest wait for the next pass.
MAX_PER_PASS = 100

_worker_lock = threading.Lock()
_worker: Optional[threading.Thread] = None


def _configured() -> bool:
    """True when the Cloudflare account and API token are set. Without them no call is made: an empty account id would
    build a wrong URL whose `404` would count as deleted."""
    return bool(config.CF_ACCOUNT_ID and config.CF_ACCESS_API_TOKEN)


def _now_ms() -> int:
    return int(time.time() * 1000)


def _attempt(claim: dict) -> bool:
    """
    Delete one claimed record's token: clear the record when Cloudflare confirms, else give it back for a later retry.

    Returns:
        True when the token is deleted (or was already gone), False when Cloudflare failed and the record waits.
    """
    try:
        access_tokens.get_client().delete(claim["token_id"])
    except access_tokens.AccessTokenError:  # the client logged the status; the record stays for the retry
        retry_at = _now_ms() + config.ACCESS_TOKEN_DELETE_RETRY_SECONDS * 1000
        attempts = db.release_access_token_deletion(claim["token_id"], claim["claimed_by"], retry_at)
        if attempts is not None:  # None: the lease lapsed and another owner holds the record now
            log_event("access_token_deletion_pending", {"device_id": claim["device_id"],
                                                        "access_token_id": claim["token_id"], "attempts": attempts})
        return False
    db.finish_access_token_deletion(claim["token_id"], claim["claimed_by"])
    return True


def delete_signed_out_token(device_id: str) -> None:
    """
    Delete the Access service token of a device that was just signed out (its revoke has committed).

    Nothing happens when the device has no token id, when another owner is already handling its record, or when the
    Cloudflare settings are empty (the record waits). A Cloudflare failure leaves the record for the retry and is not
    raised, so the sign-out still succeeds.

    Raises:
        sqlite3.Error: a database error, which is not masked (the revoke has already committed and the record is kept).
    """
    if not _configured():
        return
    claim = db.claim_access_token_deletion(LEASE_MS, device_id=device_id, now_ms=_now_ms())
    if claim is not None:
        _attempt(claim)


def retry_pending_deletions() -> int:
    """
    One retry pass: claim due records one at a time (each lease covers one call) and delete their tokens, at most
    `MAX_PER_PASS`. A failed record is due again only after the retry interval, so a pass never repeats it. Does nothing
    when the Cloudflare settings are empty.

    Returns:
        The number of tokens deleted in this pass.

    Raises:
        sqlite3.Error: a database error; the worker loop logs it and tries again on its next pass.
    """
    if not _configured():
        return 0
    deleted = 0
    for _ in range(MAX_PER_PASS):
        claim = db.claim_access_token_deletion(LEASE_MS, now_ms=_now_ms())
        if claim is None:
            break
        deleted += _attempt(claim)
    return deleted


def _run(stop: threading.Event, interval: float) -> None:
    """The worker loop: a pass at once, then one every `interval` seconds until `stop` is set. A failing pass is logged
    and the loop carries on, so one database error does not end the retries."""
    while True:
        try:
            retry_pending_deletions()
        except Exception as e:  # the background loop must outlive one failed pass; logged with its detail
            log_event("access_token_retry_error", {"error": error_detail(e)})
        if stop.wait(interval):
            return


def start_retry_worker(stop: Optional[threading.Event] = None) -> Optional[threading.Thread]:
    """
    Start this process's retry worker (a daemon thread) once; the first pass runs at once.

    Args:
        stop: set it to end the loop (the thread waits on it between passes); a new event when omitted.

    Returns:
        The started thread, or None when one is already running or the Cloudflare settings are empty (then the pending
        records, if any, are counted in the `access_token_retry_not_configured` event).
    """
    global _worker
    with _worker_lock:
        if _worker is not None:
            return None
        if not _configured():
            pending = db.count_access_token_deletions()
            if pending:
                log_event("access_token_retry_not_configured", {"pending": pending})
            return None
        _worker = threading.Thread(target=_run, args=(stop or threading.Event(), config.ACCESS_TOKEN_DELETE_RETRY_SECONDS),
                                   name="access-token-retry", daemon=True)
        _worker.start()
        return _worker
