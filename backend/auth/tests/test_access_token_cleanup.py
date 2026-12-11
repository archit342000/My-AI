import hashlib
import sqlite3
import threading
from unittest.mock import patch

import httpx
import pytest

from backend import config
from backend.auth import access_token_cleanup as cleanup
from backend.auth.access_tokens import AccessTokenClient
from backend.auth.tests.fake_access_tokens import FakeAccessTokens
from backend.database.db_layer import make_connection
from backend.database.db_wrapper import DatabaseWrapper
from backend.database.init_db import init_db

SETTINGS = dict(CF_ACCOUNT_ID="0123456789abcdef" * 2, CF_ACCESS_API_TOKEN="the-api-token", ACCESS_TOKEN_DELETE_RETRY_SECONDS=300)


@pytest.fixture
def db(tmp_path):
    path = str(tmp_path / "cleanup.db")
    with patch("backend.database.db_layer.DB_PATH", path), patch("backend.database.init_db.DB_PATH", path), \
         patch("backend.database.db_wrapper.DB_PATH", path), patch("backend.config.ADMIN_EMAIL", ""):
        init_db()
        wrapper = DatabaseWrapper()
        with patch.object(cleanup, "db", wrapper):
            yield wrapper


@pytest.fixture
def cloudflare():
    fake = FakeAccessTokens()
    with patch("backend.auth.access_tokens.get_client", return_value=fake):
        yield fake


@pytest.fixture
def settings():
    with patch.multiple(config, **SETTINGS):
        yield


@pytest.fixture
def events():
    with patch.object(cleanup, "log_event") as log:
        yield log


@pytest.fixture
def user(db):
    return db.create_user("a@x.io")


def signed_out(db, user, n=1):
    """A device with Access token `tok-<n>`, signed out: its token id is now a pending deletion."""
    device = db.create_device(user["id"], f"Phone {n}", hashlib.sha256(f"t{n}".encode()).hexdigest(),
                              access_token_id=f"tok-{n}", access_client_id=f"client-{n}.access")
    assert db.revoke_device(user["id"], device["id"]) == "revoked"
    return device


def pending():
    with make_connection() as conn:
        return {r[0]: {"attempts": r[1], "not_before": r[2], "claimed_by": r[3]}
                for r in conn.execute("SELECT token_id, attempts, not_before, claimed_by FROM access_token_deletions")}


# --- the sign-out path ---

def test_sign_out_deletes_the_token_and_clears_the_record(db, user, cloudflare, settings, events):
    device = signed_out(db, user)
    cleanup.delete_signed_out_token(device["id"])
    assert cloudflare.deleted == ["tok-1"] and pending() == {}
    events.assert_not_called()


def test_a_cloudflare_failure_keeps_the_record_for_the_retry_and_is_not_raised(db, user, cloudflare, settings, events):
    device = signed_out(db, user)
    cloudflare.fail_delete = True
    with patch.object(cleanup, "_now_ms", return_value=1_000_000):
        cleanup.delete_signed_out_token(device["id"])
    assert pending() == {"tok-1": {"attempts": 1, "not_before": 1_000_000 + 300_000, "claimed_by": None}}
    events.assert_called_once_with("access_token_deletion_pending",
                                   {"device_id": device["id"], "access_token_id": "tok-1", "attempts": 1})


def test_empty_settings_make_no_call_and_keep_the_record_unclaimed(db, user, cloudflare):
    device = signed_out(db, user)
    for empty in ({"CF_ACCOUNT_ID": ""}, {"CF_ACCESS_API_TOKEN": ""}):
        with patch.multiple(config, **{**SETTINGS, **empty}):
            cleanup.delete_signed_out_token(device["id"])
            assert cleanup.retry_pending_deletions() == 0
    assert cloudflare.deleted == [] and pending()["tok-1"] == {"attempts": 0, "not_before": 0, "claimed_by": None}


def test_a_device_without_a_record_makes_no_call(db, user, cloudflare, settings):
    device = db.create_device(user["id"], "Old", "h" * 64)
    db.revoke_device(user["id"], device["id"])
    cleanup.delete_signed_out_token(device["id"])
    assert cloudflare.deleted == []


def test_a_failed_attempt_whose_lease_was_taken_over_leaves_the_record_to_the_new_owner(db, user, cloudflare, settings, events):
    device = signed_out(db, user)
    taken = {}

    def slow_failure(token_id):  # the lease lapses during the call and another worker claims the record
        taken.update(db.claim_access_token_deletion(cleanup.LEASE_MS, now_ms=cleanup._now_ms() + cleanup.LEASE_MS))
        raise cleanup.access_tokens.AccessTokenError("Cloudflare did not delete the Access service token.")
    with patch.object(cloudflare, "delete", side_effect=slow_failure):
        cleanup.delete_signed_out_token(device["id"])
    assert pending()["tok-1"] == {"attempts": 0, "not_before": pending()["tok-1"]["not_before"],
                                  "claimed_by": taken["claimed_by"]}
    events.assert_not_called()


def test_a_database_error_on_sign_out_is_raised_not_masked(db, user, cloudflare, settings):
    device = signed_out(db, user)
    with patch.object(db, "claim_access_token_deletion", side_effect=sqlite3.OperationalError("database is locked")), \
         pytest.raises(sqlite3.OperationalError):
        cleanup.delete_signed_out_token(device["id"])
    assert cloudflare.deleted == [] and set(pending()) == {"tok-1"}


def test_a_record_held_by_another_owner_is_left_alone(db, user, cloudflare, settings):
    device = signed_out(db, user)
    other = db.claim_access_token_deletion(cleanup.LEASE_MS)  # another worker is deleting it right now
    cleanup.delete_signed_out_token(device["id"])
    assert cleanup.retry_pending_deletions() == 0
    assert cloudflare.deleted == [] and pending()["tok-1"]["claimed_by"] == other["claimed_by"]


def test_only_the_signed_out_devices_token_is_deleted(db, user, cloudflare, settings):
    signed_out(db, user, 1)
    second = signed_out(db, user, 2)
    cleanup.delete_signed_out_token(second["id"])
    assert cloudflare.deleted == ["tok-2"] and set(pending()) == {"tok-1"}


# --- the retry ---

def test_a_retry_pass_deletes_due_records_and_skips_those_not_yet_due(db, user, cloudflare, settings):
    for n in (1, 2, 3):
        signed_out(db, user, n)
    with make_connection() as conn:
        conn.execute("UPDATE access_token_deletions SET not_before = 9999999999999 WHERE token_id = 'tok-3'")
        conn.commit()
    assert cleanup.retry_pending_deletions() == 2
    assert sorted(cloudflare.deleted) == ["tok-1", "tok-2"] and set(pending()) == {"tok-3"}


def test_a_failed_retry_is_tried_once_per_pass_and_deleted_once_cloudflare_works(db, user, cloudflare, settings):
    device = signed_out(db, user)
    cloudflare.fail_delete = True
    cleanup.delete_signed_out_token(device["id"])
    assert cleanup.retry_pending_deletions() == 0  # not due again before the retry interval
    assert pending()["tok-1"]["attempts"] == 1
    cloudflare.fail_delete = False
    with patch.object(cleanup, "_now_ms", return_value=pending()["tok-1"]["not_before"]):
        assert cleanup.retry_pending_deletions() == 1
    assert cloudflare.deleted == ["tok-1"] and pending() == {}


def test_a_failing_pass_counts_each_record_once(db, user, cloudflare, settings):
    for n in (1, 2):
        signed_out(db, user, n)
    cloudflare.fail_delete = True
    assert cleanup.retry_pending_deletions() == 0
    assert {t: p["attempts"] for t, p in pending().items()} == {"tok-1": 1, "tok-2": 1}


def test_a_pass_stops_at_max_per_pass(db, user, cloudflare, settings):
    for n in (1, 2, 3):
        signed_out(db, user, n)
    with patch.object(cleanup, "MAX_PER_PASS", 2):
        assert cleanup.retry_pending_deletions() == 2
    assert len(pending()) == 1


def test_a_cloudflare_timeout_on_sign_out_keeps_the_record_for_the_retry(db, user, settings):
    device = signed_out(db, user)

    def too_slow(request):
        raise httpx.ReadTimeout("timed out", request=request)
    client = AccessTokenClient(SETTINGS["CF_ACCOUNT_ID"], "the-api-token", transport=httpx.MockTransport(too_slow))
    with patch("backend.auth.access_tokens.get_client", return_value=client), \
         patch("backend.auth.access_tokens.log_event") as client_events:
        cleanup.delete_signed_out_token(device["id"])  # does not raise
    assert pending()["tok-1"]["attempts"] == 1 and pending()["tok-1"]["claimed_by"] is None
    client_events.assert_called_once_with("access_token_delete_error",
                                          {"access_token_id": "tok-1", "status": None, "error": "ReadTimeout"})


def test_a_record_whose_lease_lapsed_does_not_hold_back_the_others(db, user, cloudflare, settings):
    signed_out(db, user, 1)  # the oldest record
    signed_out(db, user, 2)
    stuck = db.claim_access_token_deletion(cleanup.LEASE_MS, now_ms=0)  # its owner died mid-call
    assert stuck["token_id"] == "tok-1"
    with patch.object(cleanup, "MAX_PER_PASS", 1), patch.object(cleanup, "_now_ms", return_value=cleanup.LEASE_MS):
        assert cleanup.retry_pending_deletions() == 1
    assert cloudflare.deleted == ["tok-2"]


def test_a_token_already_gone_at_cloudflare_counts_as_deleted(db, user, settings):
    signed_out(db, user)
    requests = []

    def gone(request):
        requests.append(request)
        return httpx.Response(404, json={"success": False, "errors": [], "messages": [], "result": None})
    client = AccessTokenClient(SETTINGS["CF_ACCOUNT_ID"], "the-api-token", transport=httpx.MockTransport(gone))
    with patch("backend.auth.access_tokens.get_client", return_value=client), \
         patch("backend.auth.access_tokens.log_event") as client_events:
        assert cleanup.retry_pending_deletions() == 1
    assert pending() == {} and len(requests) == 1 and requests[0].method == "DELETE"
    client_events.assert_called_once_with("access_token_deleted", {"access_token_id": "tok-1", "already_gone": True})


# --- the worker ---

@pytest.fixture
def fresh_worker():
    """No worker started yet in this process, and none left behind for the next test."""
    with patch.object(cleanup, "_worker", None):
        yield


def test_the_worker_runs_a_pass_at_once_and_then_on_its_interval(fresh_worker):
    passes = []

    class Clock(threading.Event):
        """Stands in for the stop event: each wait is one interval; the third one stops the loop."""
        def wait(self, timeout=None):
            assert timeout == 300
            return len(passes) >= 3

    with patch.object(cleanup, "retry_pending_deletions", side_effect=lambda: passes.append(1)), \
         patch.multiple(config, **SETTINGS):
        thread = cleanup.start_retry_worker(Clock())
        thread.join(5)
    assert not thread.is_alive() and thread.daemon and len(passes) == 3


def test_the_worker_survives_a_failing_pass(fresh_worker):
    calls, stop = [], threading.Event()

    def flaky():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("database is locked")
        stop.set()
    with patch.object(cleanup, "retry_pending_deletions", side_effect=flaky), patch.object(cleanup, "log_event") as events, \
         patch.multiple(config, **{**SETTINGS, "ACCESS_TOKEN_DELETE_RETRY_SECONDS": 0}):
        thread = cleanup.start_retry_worker(stop)
        thread.join(5)
    assert not thread.is_alive() and len(calls) == 2
    events.assert_called_once_with("access_token_retry_error", {"error": "RuntimeError: database is locked"})


def test_the_worker_starts_once_per_process(fresh_worker):
    stop = threading.Event()
    stop.set()  # the first pass runs, then the loop ends
    with patch.object(cleanup, "retry_pending_deletions"), patch.multiple(config, **SETTINGS):
        first = cleanup.start_retry_worker(stop)
        assert cleanup.start_retry_worker(stop) is None
        first.join(5)


def test_without_settings_the_worker_does_not_start_and_names_the_pending_count(db, user, fresh_worker):
    signed_out(db, user)
    with patch.multiple(config, CF_ACCOUNT_ID="", CF_ACCESS_API_TOKEN=""), patch.object(cleanup, "log_event") as events:
        assert cleanup.start_retry_worker() is None
        assert cleanup._worker is None
    assert not any(t.name == "access-token-retry" and t.is_alive() for t in threading.enumerate())
    events.assert_called_once_with("access_token_retry_not_configured", {"pending": 1})


def test_without_settings_and_nothing_pending_nothing_is_logged(db, fresh_worker):
    with patch.multiple(config, CF_ACCOUNT_ID="", CF_ACCESS_API_TOKEN=""), patch.object(cleanup, "log_event") as events:
        assert cleanup.start_retry_worker() is None
    events.assert_not_called()
