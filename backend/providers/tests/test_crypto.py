import base64
import os
import sqlite3
from unittest.mock import patch

import pytest

from backend.database.db_layer import make_connection
from backend.database.init_db import init_db
from backend.providers import crypto
from backend.providers.crypto import (
    ProviderKeyError, check_provider_secret, clear_provider_key, get_provider_key, set_provider_key,
)

SECRET = "s3cret-" + "x" * 40
OTHER_SECRET = "different-" + "y" * 40
PLAINTEXT = "sk-DISTINCTIVE-plaintext-key-0123456789"


@pytest.fixture
def db_path(tmp_path):
    path = str(tmp_path / "chats.db")
    with patch("backend.database.db_layer.DB_PATH", path), patch("backend.database.init_db.DB_PATH", path), \
         patch("backend.database.db_wrapper.DB_PATH", path), patch("backend.config.ADMIN_EMAIL", "admin@test"), \
         patch("backend.database.wrapper.provider_ops.log_event"):
        init_db()
        yield path


@pytest.fixture(autouse=True)
def secret():
    with patch("backend.config.PROVIDER_KEY_SECRET", SECRET):
        yield


@pytest.fixture
def db(db_path):
    return crypto.db


def _provider(db, name="OpenAI"):
    return db.create_provider(name, "openai", "https://api.openai.com/v1")


def _stored(db_path, provider_id):
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute("SELECT key_encrypted FROM providers WHERE id = ?", (provider_id,)).fetchone()[0]
    finally:
        conn.close()


def test_round_trip_and_provider_without_a_key(db):
    p = _provider(db)
    assert get_provider_key(p["id"]) is None
    assert set_provider_key(p["id"], PLAINTEXT) is True
    assert get_provider_key(p["id"]) == PLAINTEXT
    assert db.get_provider(p["id"])["has_key"] is True
    assert clear_provider_key(p["id"]) is True
    assert get_provider_key(p["id"]) is None and db.get_provider(p["id"])["has_key"] is False


def test_unknown_provider_returns_false_and_none(db):
    assert set_provider_key("missing", PLAINTEXT) is False
    assert clear_provider_key("missing") is False
    assert get_provider_key("missing") is None


def test_two_seals_of_the_same_key_differ_and_use_the_v1_format(db, db_path):
    p = _provider(db)
    set_provider_key(p["id"], PLAINTEXT)
    first = _stored(db_path, p["id"])
    set_provider_key(p["id"], PLAINTEXT)
    second = _stored(db_path, p["id"])
    assert first != second and first.startswith("v1.") and second.startswith("v1.")
    raw = base64.urlsafe_b64decode(first[3:])
    assert len(raw) == 12 + len(PLAINTEXT) + 16


def test_token_moved_to_another_provider_does_not_decrypt(db, db_path):
    a, b = _provider(db, "a"), _provider(db, "b")
    set_provider_key(a["id"], PLAINTEXT)
    db.set_provider_key_token(b["id"], _stored(db_path, a["id"]))
    with pytest.raises(ProviderKeyError, match="cannot decrypt provider key"):
        get_provider_key(b["id"])
    assert get_provider_key(a["id"]) == PLAINTEXT


def test_flipped_byte_and_malformed_tokens_fail(db, db_path):
    p = _provider(db)
    set_provider_key(p["id"], PLAINTEXT)
    raw = bytearray(base64.urlsafe_b64decode(_stored(db_path, p["id"])[3:]))
    raw[14] ^= 1
    for token in ("v1." + base64.urlsafe_b64encode(bytes(raw)).decode(), "v1.", "v1.!!!not-base64!!!", "v1.AAAA",
                  "v2." + base64.urlsafe_b64encode(bytes(raw)).decode()):
        with patch.object(db, "get_provider_key_token", return_value=token):
            with pytest.raises(ProviderKeyError, match="cannot decrypt provider key"):
                get_provider_key(p["id"])


def test_wrong_secret_fails(db):
    p = _provider(db)
    set_provider_key(p["id"], PLAINTEXT)
    with patch("backend.config.PROVIDER_KEY_SECRET", OTHER_SECRET):
        with pytest.raises(ProviderKeyError, match="cannot decrypt provider key"):
            get_provider_key(p["id"])


@pytest.mark.parametrize("bad_secret", ["", "short", "x" * 31])
def test_missing_or_short_secret_fails_with_a_fixed_message(db, bad_secret):
    p = _provider(db)
    with patch("backend.config.PROVIDER_KEY_SECRET", bad_secret):
        with pytest.raises(ProviderKeyError, match="PROVIDER_KEY_SECRET is not set or too short") as exc:
            set_provider_key(p["id"], PLAINTEXT)
    assert str(exc.value) == "PROVIDER_KEY_SECRET is not set or too short"
    assert db.get_provider(p["id"])["has_key"] is False


def test_a_secret_of_exactly_the_minimum_length_works(db):
    p = _provider(db)
    with patch("backend.config.PROVIDER_KEY_SECRET", "k" * 32):
        set_provider_key(p["id"], PLAINTEXT)
        assert get_provider_key(p["id"]) == PLAINTEXT


@pytest.mark.parametrize("bad", ["", " ", "sk with space", "sk\nnewline", "sk\ttab", "sk\x00nul", "sk\x7f", "sk-abc\ud83dDEF", None, 5, b"bytes"])
def test_invalid_plaintext_keys_are_rejected(db, bad):
    p = _provider(db)
    with pytest.raises(ProviderKeyError, match="invalid provider key"):
        set_provider_key(p["id"], bad)
    assert db.get_provider(p["id"])["has_key"] is False


def test_unicode_key_round_trips(db):
    p = _provider(db)
    set_provider_key(p["id"], "kéy-日本語-🔑")
    assert get_provider_key(p["id"]) == "kéy-日本語-🔑"


def test_plaintext_is_absent_at_rest(db, db_path):
    p = _provider(db)
    set_provider_key(p["id"], PLAINTEXT)
    token = _stored(db_path, p["id"])
    assert token.startswith("v1.")
    assert PLAINTEXT not in token
    conn = make_connection()
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.commit()
    conn.close()
    needles = [PLAINTEXT.encode(), base64.b64encode(PLAINTEXT.encode()), base64.urlsafe_b64encode(PLAINTEXT.encode()),
               SECRET.encode()]
    for path in (db_path, db_path + "-wal"):
        if os.path.exists(path):
            with open(path, "rb") as f:
                data = f.read()
            for needle in needles:
                assert needle not in data, path
    with open(db_path, "rb") as f:
        assert token.encode() in f.read()  # the checkpoint moved the sealed token into the main file


def _fail(call):
    with pytest.raises(Exception) as exc:
        call()
    return exc.value


def test_no_error_text_cause_or_log_holds_the_key_or_the_secret(db, db_path):
    p = _provider(db)
    set_provider_key(p["id"], PLAINTEXT)
    errors = []
    errors.append(_fail(lambda: set_provider_key(p["id"], PLAINTEXT + " bad")))
    with patch("backend.config.PROVIDER_KEY_SECRET", OTHER_SECRET):
        errors.append(_fail(lambda: get_provider_key(p["id"])))
        errors.append(_fail(check_provider_secret))
    with patch("backend.config.PROVIDER_KEY_SECRET", ""):
        errors.append(_fail(lambda: set_provider_key(p["id"], PLAINTEXT)))
        errors.append(_fail(check_provider_secret))
    token = _stored(db_path, p["id"])
    for exc in errors:
        text = str(exc) + repr(exc)
        for secret_value in (PLAINTEXT, SECRET, OTHER_SECRET, token):
            assert secret_value not in text
        assert exc.__cause__ is None and (exc.__suppress_context__ or exc.__context__ is None)


def test_nothing_is_logged_by_crypto(db, caplog):
    p = _provider(db)
    with caplog.at_level("DEBUG"), patch("backend.database.wrapper.provider_ops.log_event") as log_event:
        set_provider_key(p["id"], PLAINTEXT)
        get_provider_key(p["id"])
        check_provider_secret()
        clear_provider_key(p["id"])
    assert PLAINTEXT not in caplog.text and SECRET not in caplog.text
    assert PLAINTEXT not in repr(log_event.call_args_list) and SECRET not in repr(log_event.call_args_list)


def test_check_passes_with_no_keys_and_no_secret(db):
    _provider(db)
    with patch("backend.config.PROVIDER_KEY_SECRET", ""):
        check_provider_secret()


def test_check_with_a_key_and_no_secret_names_the_provider_not_the_token(db, db_path):
    p = _provider(db, "OpenAI")
    set_provider_key(p["id"], PLAINTEXT)
    token = _stored(db_path, p["id"])
    with patch("backend.config.PROVIDER_KEY_SECRET", ""):
        with pytest.raises(RuntimeError, match="PROVIDER_KEY_SECRET is not set or too short") as exc:
            check_provider_secret()
    assert "OpenAI" in str(exc.value) and token not in str(exc.value)


def test_check_with_the_wrong_secret_raises_and_with_the_right_one_passes(db):
    p = _provider(db, "OpenAI")
    set_provider_key(p["id"], PLAINTEXT)
    check_provider_secret()
    with patch("backend.config.PROVIDER_KEY_SECRET", OTHER_SECRET):
        with pytest.raises(RuntimeError, match=r"cannot decrypt the stored keys of provider\(s\): OpenAI"):
            check_provider_secret()


def test_check_names_only_the_undecryptable_provider(db):
    good, bad = _provider(db, "good"), _provider(db, "bad")
    set_provider_key(good["id"], PLAINTEXT)
    with patch("backend.config.PROVIDER_KEY_SECRET", OTHER_SECRET):
        set_provider_key(bad["id"], PLAINTEXT)
    with pytest.raises(RuntimeError) as exc:
        check_provider_secret()
    assert "bad" in str(exc.value).split("provider(s):")[1] and "good" not in str(exc.value)


def test_provider_without_a_key_is_ignored_by_the_check(db):
    p = _provider(db, "withkey")
    _provider(db, "nokey")
    set_provider_key(p["id"], PLAINTEXT)
    check_provider_secret()
