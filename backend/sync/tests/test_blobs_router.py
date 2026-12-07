import hashlib
import io
import os
from unittest.mock import patch

import pytest
from flask import Flask, request

from backend.sync import blobs
from backend.sync.blobs_router import blobs_bp


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def app(login_as, blob_env):
    flask_app = Flask(__name__)
    flask_app.register_blueprint(blobs_bp, url_prefix="/api/sync/blobs")
    return flask_app


@pytest.fixture
def client_as(app, login_as):
    def _client(user):
        login_as(app, user)
        return app.test_client()
    return _client


def put(client, body, sha256=None, content_type="text/plain"):
    return client.put(f"/api/sync/blobs/{sha256 or sha(body)}", data=body, content_type=content_type)


def test_put_then_get_returns_bytes_and_headers(client_as, user_a):
    c = client_as(user_a)
    body = b"hello blob"
    r = put(c, body, content_type="text/plain; charset=utf-8")
    assert r.status_code == 201 and r.get_json() == {"sha256": sha(body), "size": len(body)}
    r = c.get(f"/api/sync/blobs/{sha(body)}")
    assert r.status_code == 200 and r.data == body
    assert r.mimetype == "text/plain"
    assert r.headers["Content-Disposition"].startswith("attachment")
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["Content-Security-Policy"] == "sandbox"
    assert r.headers["ETag"] == f'"{sha(body)}"'
    assert r.headers["Cache-Control"] == "private"
    assert r.headers["Content-Length"] == str(len(body))


def test_put_twice_is_201_then_200(client_as, user_a):
    c = client_as(user_a)
    assert put(c, b"twice").status_code == 201
    r = put(c, b"twice")
    assert r.status_code == 200 and r.get_json()["size"] == 5


def test_wrong_hash_is_400_and_stores_nothing(client_as, user_a, blob_env):
    data_dir, db = blob_env
    c = client_as(user_a)
    r = put(c, b"actual", sha256="0" * 64)
    assert r.status_code == 400 and r.get_json()["code"] == "hash_mismatch"
    assert db.get_attachment_blob(user_a["id"], "0" * 64) is None
    assert not os.path.exists(os.path.join(data_dir, "blobs", user_a["id"]))


def test_over_limit_by_content_length_is_413_with_code(client_as, user_a):
    r = put(client_as(user_a), b"x" * 1025)
    assert r.status_code == 413 and r.get_json()["code"] == "payload_too_large"


def test_over_limit_chunked_body_is_413(client_as, user_a, blob_env):
    data_dir, _ = blob_env
    body = b"x" * 5000
    seen = {}
    real = blobs.store_blob

    def spy(*args, **kwargs):
        seen["length"] = request.content_length
        return real(*args, **kwargs)

    c = client_as(user_a)
    inner = c.application.wsgi_app

    def without_length(environ, start_response):
        environ.pop("CONTENT_LENGTH", None)
        environ["wsgi.input_terminated"] = True
        return inner(environ, start_response)

    c.application.wsgi_app = without_length
    with patch("backend.sync.blobs_router.blobs.store_blob", side_effect=spy):
        r = c.put(f"/api/sync/blobs/{sha(body)}", input_stream=io.BytesIO(body))
    assert seen == {"length": None}  # reached the streaming limit, not the Content-Length pre-check
    assert r.status_code == 413 and r.get_json()["code"] == "payload_too_large"
    assert not os.listdir(os.path.join(data_dir, "blobs", ".tmp"))


def test_request_entity_too_large_from_stream_maps_to_sync_413(client_as, user_a):
    from werkzeug.exceptions import RequestEntityTooLarge
    with patch("backend.sync.blobs_router.blobs.store_blob", side_effect=RequestEntityTooLarge()):
        r = put(client_as(user_a), b"abc")
    assert r.status_code == 413 and r.get_json()["code"] == "payload_too_large"


def test_malformed_hash_put_400_get_and_head_404(client_as, user_a):
    c = client_as(user_a)
    r = c.put("/api/sync/blobs/NOTAHASH", data=b"x")
    assert r.status_code == 400 and r.get_json()["code"] == "invalid_request"
    assert c.get("/api/sync/blobs/NOTAHASH").status_code == 404
    assert c.head("/api/sync/blobs/NOTAHASH").status_code == 404


def test_foreign_hash_is_404_and_users_are_separate(client_as, user_a, user_b, blob_env):
    _, db = blob_env
    body = b"owned by a"
    put(client_as(user_a), body)
    cb = client_as(user_b)
    assert cb.get(f"/api/sync/blobs/{sha(body)}").status_code == 404
    assert cb.head(f"/api/sync/blobs/{sha(body)}").status_code == 404
    assert put(cb, body).status_code == 201
    assert blobs.blob_path(user_a["id"], sha(body)) != blobs.blob_path(user_b["id"], sha(body))
    assert client_as(user_a).get(f"/api/sync/blobs/{sha(body)}").data == body


def test_admin_cannot_read_another_users_blob(client_as, user_a, admin_a, user_b):
    body = b"b's file"
    put(client_as(user_b), body)
    assert client_as(admin_a).get(f"/api/sync/blobs/{sha(body)}").status_code == 404


def test_unknown_and_foreign_404_bodies_are_identical(client_as, user_a, user_b):
    body = b"secret"
    put(client_as(user_a), body)
    foreign = client_as(user_b).get(f"/api/sync/blobs/{sha(body)}")
    unknown = client_as(user_b).get(f"/api/sync/blobs/{'1' * 64}")
    assert foreign.status_code == unknown.status_code == 404
    assert foreign.data == unknown.data
    malformed = client_as(user_b).get("/api/sync/blobs/NOTAHASH")
    assert malformed.status_code == 404 and malformed.data == foreign.data
    assert foreign.get_json() == {"error": "Not found", "code": "not_found"}


def test_head_of_stored_hash_is_200_without_body(client_as, user_a):
    c = client_as(user_a)
    body = b"head me"
    put(c, body)
    r = c.head(f"/api/sync/blobs/{sha(body)}")
    assert r.status_code == 200 and r.data == b""
    assert r.headers["Content-Length"] == str(len(body))


def test_missing_file_with_row_is_404_and_logs(client_as, user_a):
    c = client_as(user_a)
    body = b"vanishing"
    put(c, body)
    os.remove(blobs.blob_path(user_a["id"], sha(body)))
    with patch("backend.sync.blobs_router.log_event") as log:
        r = c.get(f"/api/sync/blobs/{sha(body)}")
    assert r.status_code == 404
    log.assert_called_once()
    assert log.call_args.args[0] == "sync_blob_missing_error"


def test_no_user_in_context_is_403(app):
    with patch("backend.sync.blobs_router.current_user_id", return_value=None):
        c = app.test_client()
        assert c.put(f"/api/sync/blobs/{'a' * 64}", data=b"x").status_code == 403
        assert c.get(f"/api/sync/blobs/{'a' * 64}").status_code == 403


def test_storage_failure_is_500_with_fixed_message_and_event(client_as, user_a):
    with patch("backend.sync.blobs_router.blobs.store_blob", side_effect=OSError("disk full")), \
         patch("backend.sync.blobs_router.log_event") as log:
        r = put(client_as(user_a), b"abc")
    assert r.status_code == 500
    assert r.get_json() == {"error": "Could not store the attachment. Try again.", "code": "server_error"}
    assert log.call_args.args[0] == "sync_blob_error"
    assert "disk full" in log.call_args.args[1]["error"]


def test_missing_content_type_stored_as_octet_stream(client_as, user_a):
    c = client_as(user_a)
    body = b"\x00\x01"
    r = c.put(f"/api/sync/blobs/{sha(body)}", data=body, content_type="")
    assert r.status_code == 201
    assert c.get(f"/api/sync/blobs/{sha(body)}").mimetype == "application/octet-stream"


def test_unreadable_file_with_row_is_500_json_and_event(client_as, user_a):
    c = client_as(user_a)
    body = b"perm"
    put(c, body)
    with patch("backend.sync.blobs_router.open", side_effect=PermissionError("denied"), create=True), \
         patch("backend.sync.blobs_router.log_event") as log:
        r = c.get(f"/api/sync/blobs/{sha(body)}")
    assert r.status_code == 500 and r.get_json()["code"] == "server_error"
    assert log.call_args.args[0] == "sync_blob_error"
