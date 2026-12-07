import json
import threading
from unittest.mock import patch

import pytest

from backend.database.wrapper.tests.sync_helpers import log_rows, migrated_db, query
from backend.user_data.validators import UserDataError

U, V = "user-u", "user-v"


@pytest.fixture
def db():
    with migrated_db() as wrapper:
        yield wrapper


def test_round_trip_with_log_rows(db):
    assert db.set_user_setting(U, "theme", {"mode": "dark"}) == 1
    assert db.get_user_settings(U) == {"theme": '{"mode": "dark"}'}
    assert db.set_user_setting(U, "theme", {"mode": "light"}) == 2
    assert db.get_user_settings(U) == {"theme": '{"mode": "light"}'}
    assert db.delete_user_setting(U, "theme") is True
    assert db.get_user_settings(U) == {}
    assert [(r["ref"], r["rev"], r["user_id"]) for r in log_rows("setting")] == [("theme", 1, U), ("theme", 2, U), ("theme", 3, U)]


def test_the_same_value_twice_logs_once(db):
    db.set_user_setting(U, "theme", "dark")
    assert db.set_user_setting(U, "theme", "dark") == 1
    assert len(log_rows("setting")) == 1


def test_delete_then_set_again_revives_with_the_new_value(db):
    db.set_user_setting(U, "theme", "dark")
    db.delete_user_setting(U, "theme")
    assert db.delete_user_setting(U, "theme") is False
    assert db.set_user_setting(U, "theme", "light") == 3
    assert db.get_user_settings(U) == {"theme": '"light"'}
    row = query("SELECT * FROM user_settings")[0]
    assert row["deleted_at"] is None and json.loads(row["field_ts"]).keys() == {"value"}


def test_users_never_see_each_other(db):
    db.set_user_setting(U, "theme", "u")
    db.set_user_setting(V, "theme", "v")
    db.set_user_setting(V, "other", 1)
    assert db.get_user_settings(U) == {"theme": '"u"'}
    assert db.delete_user_setting(U, "other") is False
    assert db.delete_user_setting(V, "theme") is True
    assert db.get_user_settings(U) == {"theme": '"u"'} and db.get_user_settings(V) == {"other": "1"}


def test_the_cap_refuses_a_new_key_but_allows_update_and_delete_and_counts_revival(db):
    with patch("backend.config.USER_SETTINGS_MAX", 2):
        db.set_user_setting(U, "a", 1)
        db.set_user_setting(U, "b", 1)
        with pytest.raises(UserDataError) as e:
            db.set_user_setting(U, "c", 1)
        assert e.value.reason == "limit"
        assert db.set_user_setting(U, "a", 2) == 2
        db.delete_user_setting(U, "a")
        db.set_user_setting(U, "c", 1)  # room again
        with pytest.raises(UserDataError):
            db.set_user_setting(U, "a", 3)  # reviving would be the third live one
        assert db.delete_user_setting(U, "b") is True
        assert db.set_user_setting(V, "a", 1) == 1  # the cap is per user


def test_invalid_input_raises_and_writes_nothing(db):
    for key, value in (("Bad", 1), ("password", 1), ("ok", {"token": 1}), ("ok", float("nan"))):
        with pytest.raises(UserDataError):
            db.set_user_setting(U, key, value)
    assert query("SELECT * FROM user_settings") == [] and log_rows() == []


def test_a_user_id_is_required(db):
    for call in (lambda: db.get_user_settings(""), lambda: db.set_user_setting("", "a", 1), lambda: db.delete_user_setting(None, "a")):
        with pytest.raises(ValueError):
            call()


def test_the_device_id_is_recorded(db):
    db.set_user_setting(U, "theme", 1, origin_device_id="dev-1")
    db.delete_user_setting(U, "theme", origin_device_id="dev-2")
    assert [r["origin_device_id"] for r in log_rows("setting")] == ["dev-1", "dev-2"]


def test_two_threads_setting_different_keys_both_land(db):
    barrier = threading.Barrier(2)
    errors = []

    def work(key):
        try:
            barrier.wait()
            db.set_user_setting(U, key, key)
        except Exception as e:  # pragma: no cover - reported by the assertion below
            errors.append(e)

    threads = [threading.Thread(target=work, args=(k,)) for k in ("a", "b")]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert errors == [] and set(db.get_user_settings(U)) == {"a", "b"}
