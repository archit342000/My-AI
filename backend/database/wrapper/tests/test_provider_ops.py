import json
import logging
import os
import shutil
import tempfile
from unittest.mock import patch

import pytest

from backend.database.db_layer import make_connection
from backend.database.db_wrapper import DatabaseWrapper
from backend.database.init_db import init_db

import base64

TOKEN = "v1." + base64.urlsafe_b64encode(b"DISTINCTIVE-token-9f8e7d6c5b4a-0123456789").decode()
TOKEN_B = "v1." + base64.urlsafe_b64encode(b"OTHER-token-1a2b3c4d5e6f-0123456789ab").decode()
INTERNAL_GETTERS = {"get_provider_key_token", "get_provider_key_tokens"}


@pytest.fixture
def db():
    tmp_dir = tempfile.mkdtemp()
    db_path = os.path.join(tmp_dir, "test_chats.db")
    with patch("backend.database.db_layer.DB_PATH", db_path), \
         patch("backend.database.init_db.DB_PATH", db_path), \
         patch("backend.database.db_wrapper.DB_PATH", db_path), \
         patch("backend.config.ADMIN_EMAIL", "admin@test"), \
         patch("backend.database.wrapper.provider_ops.log_event") as log_event:
        init_db()
        wrapper = DatabaseWrapper()
        wrapper.log_event_mock = log_event
        yield wrapper
    shutil.rmtree(tmp_dir)


def _make(db, name="OpenAI", kind="openai", url="https://api.openai.com/v1", **kw):
    return db.create_provider(name, kind, url, **kw)


def test_create_and_read_providers(db):
    p = _make(db, name=" Local ", kind="llamacpp", url=" http://llama:8080 ")
    assert set(p) == {"id", "name", "kind", "base_url", "enabled", "has_key", "created_at", "updated_at"}
    assert (p["name"], p["kind"], p["base_url"], p["enabled"], p["has_key"]) == ("Local", "llamacpp", "http://llama:8080", True, False)
    assert db.get_provider(p["id"]) == p
    assert db.get_provider_by_name("LOCAL") == p
    assert db.get_provider("missing") is None and db.get_provider_by_name("nope") is None
    assert db.get_provider_by_name(None) is None
    b = _make(db, name="anthropic", kind="anthropic", url="https://api.anthropic.com", enabled=False)
    assert [x["name"] for x in db.list_providers()] == ["anthropic", "Local"]
    assert [x["name"] for x in db.list_providers(enabled_only=True)] == ["Local"]
    assert b["enabled"] is False


@pytest.mark.parametrize("kwargs", [
    {"name": ""}, {"name": "   "}, {"name": "x" * 65}, {"name": "a/b"}, {"name": "a\nb"}, {"name": "a\x7fb"}, {"name": None},
    {"kind": "gemini"}, {"kind": None},
    {"url": "ftp://x"}, {"url": "api.openai.com"}, {"url": ""}, {"url": None},
    {"key_token": "plain-text-api-key"}, {"key_token": "v1."}, {"key_token": 5},
    {"key_token": "v1.sk-plaintext-looking"}, {"key_token": "v1.has space"}, {"key_token": "v1.AAAA"},
])
def test_create_provider_rejects_bad_input(db, kwargs):
    with pytest.raises(ValueError):
        _make(db, **kwargs)
    assert db.list_providers() == []


def test_name_of_exactly_64_characters_is_accepted(db):
    assert _make(db, name="n" * 64)["name"] == "n" * 64


def test_duplicate_name_in_any_case_raises_value_error_without_the_cause(db):
    _make(db, name="OpenAI")
    with pytest.raises(ValueError, match="provider name already in use") as exc:
        _make(db, name="openai")
    assert exc.value.__cause__ is None and exc.value.__suppress_context__ is True
    assert len(db.list_providers()) == 1


def test_update_provider_changes_only_given_fields_and_rejects_bad_ones(db):
    p = _make(db)
    q = _make(db, name="Other")
    u = db.update_provider(p["id"], base_url="https://proxy.example/v1", enabled=False)
    assert (u["name"], u["base_url"], u["enabled"], u["kind"]) == ("OpenAI", "https://proxy.example/v1", False, "openai")
    assert u["updated_at"] >= p["updated_at"]
    assert db.update_provider(p["id"], name="Renamed")["name"] == "Renamed"
    assert db.update_provider(p["id"])["name"] == "Renamed"  # nothing to change
    with pytest.raises(ValueError, match="already in use"):
        db.update_provider(p["id"], name="OTHER")
    with pytest.raises(ValueError):
        db.update_provider(p["id"], base_url="nope")
    with pytest.raises(ValueError):
        db.update_provider(p["id"], name="a/b")
    assert db.get_provider(q["id"])["name"] == "Other"
    assert db.update_provider("missing", name="x") is None


def test_key_token_set_clear_and_has_key_toggle(db):
    p = _make(db)
    assert db.get_provider_key_token(p["id"]) is None
    assert db.set_provider_key_token(p["id"], TOKEN) is True
    assert db.get_provider(p["id"])["has_key"] is True
    assert db.get_provider_key_token(p["id"]) == TOKEN
    assert db.set_provider_key_token(p["id"], None) is True
    assert db.get_provider(p["id"])["has_key"] is False and db.get_provider_key_token(p["id"]) is None
    assert db.set_provider_key_token("missing", TOKEN) is False
    assert db.set_provider_key_token("missing", None) is False
    assert db.get_provider_key_token("missing") is None


@pytest.mark.parametrize("bad", ["sk-plaintext", "", "v1.", "V1.abc", 7, "v1.sk-plaintext-looking"])
def test_plaintext_looking_token_is_rejected_on_set(db, bad):
    p = _make(db)
    with pytest.raises(ValueError, match="provider key must be an encrypted token"):
        db.set_provider_key_token(p["id"], bad)
    assert db.get_provider(p["id"])["has_key"] is False


def test_get_provider_key_tokens_lists_exactly_the_providers_with_a_key(db):
    a = _make(db, name="a", key_token=TOKEN)
    _make(db, name="b")
    c = _make(db, name="c", key_token=TOKEN_B)
    assert db.get_provider_key_tokens() == [{"id": a["id"], "name": "a", "token": TOKEN},
                                            {"id": c["id"], "name": "c", "token": TOKEN_B}]
    assert db.get_provider_key_token(a["id"]) == TOKEN and db.get_provider_key_token(c["id"]) == TOKEN_B


def test_delete_provider_cascades_to_models(db):
    p = _make(db)
    db.upsert_provider_model(p["id"], "gpt")
    assert db.delete_provider(p["id"]) is True
    assert db.delete_provider(p["id"]) is False
    assert db.get_provider(p["id"]) is None and db.list_provider_models() == []


def test_models_upsert_list_update_delete(db):
    p, q = _make(db), _make(db, name="Q")
    m = db.upsert_provider_model(p["id"], " gpt-5 ", context_window=128000, capabilities={"vision": True})
    assert (m["provider_id"], m["model_id"], m["context_window"], m["capabilities"], m["enabled"]) == (p["id"], "gpt-5", 128000, {"vision": True}, True)
    again = db.upsert_provider_model(p["id"], "gpt-5", context_window=None, enabled=False)
    assert (again["context_window"], again["capabilities"], again["enabled"], again["created_at"]) == (None, {}, False, m["created_at"])
    db.upsert_provider_model(q["id"], "m1")
    db.upsert_provider_model(p["id"], "a-model")
    assert [x["model_id"] for x in db.list_provider_models(p["id"])] == ["a-model", "gpt-5"]
    assert len(db.list_provider_models()) == 3
    assert [x["model_id"] for x in db.list_provider_models(p["id"], enabled_only=True)] == ["a-model"]

    u = db.update_provider_model(p["id"], "a-model", context_window=4096)
    assert u["context_window"] == 4096 and u["enabled"] is True and u["capabilities"] == {}
    u = db.update_provider_model(p["id"], "a-model", enabled=False)
    assert u["context_window"] == 4096 and u["enabled"] is False  # window left alone
    u = db.update_provider_model(p["id"], "a-model", context_window=None, capabilities={"tools": True})
    assert u["context_window"] is None and u["capabilities"] == {"tools": True}
    assert db.update_provider_model(p["id"], "a-model")["model_id"] == "a-model"
    assert db.update_provider_model(p["id"], "missing", enabled=True) is None
    assert db.update_provider_model(p["id"], "missing") is None

    assert db.delete_provider_model(p["id"], "a-model") is True
    assert db.delete_provider_model(p["id"], "a-model") is False


@pytest.mark.parametrize("kwargs", [
    {"model_id": ""}, {"model_id": "  "}, {"model_id": None},
    {"context_window": 0}, {"context_window": -1}, {"context_window": 1.5}, {"context_window": True}, {"context_window": "9"},
    {"capabilities": []}, {"capabilities": {"vision": "yes"}}, {"capabilities": {1: True}},
])
def test_model_validation(db, kwargs):
    p = _make(db)
    args = {"model_id": "m", **kwargs}
    with pytest.raises(ValueError):
        db.upsert_provider_model(p["id"], **args)
    assert db.list_provider_models() == []
    if "model_id" not in kwargs:
        db.upsert_provider_model(p["id"], "m")
        with pytest.raises(ValueError):
            db.update_provider_model(p["id"], "m", **kwargs)


def test_model_of_an_unknown_provider_raises_value_error(db):
    with pytest.raises(ValueError, match="unknown provider") as exc:
        db.upsert_provider_model("missing", "m")
    assert exc.value.__cause__ is None


def _public_calls(db, p, q):
    """Every public method (the internal getters excluded), called so that each returns something."""
    return {
        "create": lambda: _make(db, name="Fresh"),
        "get_provider": lambda: db.get_provider(p["id"]),
        "get_provider_by_name": lambda: db.get_provider_by_name("OpenAI"),
        "list_providers": lambda: db.list_providers(),
        "list_providers_enabled": lambda: db.list_providers(enabled_only=True),
        "update_provider": lambda: db.update_provider(p["id"], enabled=True),
        "set_provider_key_token": lambda: db.set_provider_key_token(p["id"], TOKEN),
        "upsert_provider_model": lambda: db.upsert_provider_model(p["id"], "m"),
        "list_provider_models": lambda: db.list_provider_models(),
        "update_provider_model": lambda: db.update_provider_model(p["id"], "m", enabled=True),
        "delete_provider_model": lambda: db.delete_provider_model(p["id"], "m"),
        "delete_provider": lambda: db.delete_provider(q["id"]),
    }


def test_no_returned_structure_contains_the_key_token_or_a_key_column(db, caplog):
    p = _make(db, key_token=TOKEN)
    q = _make(db, name="Q", key_token=TOKEN_B)
    caplog.set_level(logging.DEBUG)
    for name, call in _public_calls(db, p, q).items():
        text = json.dumps(call())
        assert TOKEN not in text and TOKEN_B not in text, name
        assert "key_encrypted" not in text, name
    assert all(TOKEN not in r.getMessage() and TOKEN_B not in r.getMessage() for r in caplog.records)


def test_public_method_set_is_covered_by_the_leak_test(db):
    p, q = _make(db), _make(db, name="Q")
    covered_methods = {"create_provider", "get_provider", "get_provider_by_name", "list_providers", "update_provider",
                       "set_provider_key_token", "upsert_provider_model", "list_provider_models", "update_provider_model",
                       "delete_provider_model", "delete_provider"}
    public = {m for m in dir(DatabaseWrapper)
              if m.endswith(("provider", "providers", "provider_by_name", "provider_model", "provider_models", "key_token"))
              and not m.startswith("_")} - INTERNAL_GETTERS
    assert public == covered_methods
    assert len(_public_calls(db, p, q)) >= len(covered_methods)


def test_log_events_and_errors_never_carry_the_token(db):
    p = _make(db, key_token=TOKEN)
    db.update_provider(p["id"], name="Renamed")
    db.set_provider_key_token(p["id"], TOKEN_B)
    db.set_provider_key_token(p["id"], None)
    db.delete_provider(p["id"])
    events = [c.args for c in db.log_event_mock.call_args_list]
    assert [e[0] for e in events] == ["provider_created", "provider_updated", "provider_key_set", "provider_key_cleared", "provider_deleted"]
    assert TOKEN not in json.dumps(events) and TOKEN_B not in json.dumps(events)
    assert events[0][1] == {"provider_id": p["id"], "name": "OpenAI", "kind": "openai"}
    assert events[1][1] == {"provider_id": p["id"], "changed": ["name"]}
    assert events[2][1] == {"provider_id": p["id"]}


def test_exception_texts_do_not_contain_the_token(db):
    _make(db, name="dup", key_token=TOKEN)
    with pytest.raises(ValueError) as dup:
        _make(db, name="DUP", key_token=TOKEN_B)
    with pytest.raises(ValueError) as bad:
        db.set_provider_key_token("x", TOKEN.replace("v1.", "plain"))
    for exc in (dup, bad):
        assert TOKEN not in str(exc.value) + repr(exc.value) and TOKEN_B not in str(exc.value) + repr(exc.value)
        assert "DISTINCTIVE" not in str(exc.value) and "plain" not in str(exc.value)


def test_database_errors_are_logged_without_values_and_re_raised(db, caplog):
    p = _make(db, key_token=TOKEN)
    with patch("backend.database.wrapper.provider_ops.make_connection", side_effect=RuntimeError(f"boom {TOKEN}")):
        with caplog.at_level(logging.ERROR):
            with pytest.raises(RuntimeError):
                db.get_provider(p["id"])
    assert TOKEN not in caplog.text and "get_provider error: RuntimeError" in caplog.text


def test_provider_rows_are_not_in_the_sync_log(db):
    p = _make(db, key_token=TOKEN)
    conn = make_connection()
    assert conn.execute("SELECT COUNT(*) FROM sync_changes").fetchone()[0] == 0
    assert conn.execute("SELECT key_encrypted FROM providers WHERE id = ?", (p["id"],)).fetchone()[0] == TOKEN
    conn.close()


# --- apply_provider_model_refresh ---

def _refresh_provider(db):
    p = _make(db)
    db.upsert_provider_model(p["id"], "hand", 4096, {"tools": False}, enabled=False)
    db.upsert_provider_model(p["id"], "nul", None, {"vision": True}, enabled=True)
    return p


def _add(model_id, window=None, enabled=False):
    return {"model_id": model_id, "context_window": window, "capabilities": {"tools": True}, "enabled": enabled}


def test_refresh_inserts_new_rows_and_fills_only_null_windows(db):
    p = _refresh_provider(db)
    added, updated = db.apply_provider_model_refresh(p["id"], [_add("new", 99), _add("hand", 1, True)],
                                                     [("nul", 8000), ("hand", 5)])
    assert (added, updated) == (["new"], ["nul"])
    rows = {m["model_id"]: m for m in db.list_provider_models(p["id"])}
    assert rows["new"]["context_window"] == 99 and rows["new"]["enabled"] is False
    assert rows["nul"]["context_window"] == 8000 and rows["nul"]["capabilities"] == {"vision": True} and rows["nul"]["enabled"] is True
    assert rows["hand"]["context_window"] == 4096 and rows["hand"]["enabled"] is False and rows["hand"]["capabilities"] == {"tools": False}
    assert db.apply_provider_model_refresh(p["id"], [_add("new", 99)], [("nul", 8000)]) == ([], [])


def test_refresh_is_all_or_nothing_and_rejects_bad_values(db):
    p = _refresh_provider(db)
    before = db.list_provider_models(p["id"])
    for adds, sets in (([_add("ok"), {"model_id": "bad", "context_window": 0, "capabilities": {}, "enabled": True}], []),
                       ([_add("ok")], [("nul", -1)]), ([_add("ok"), _add("  ")], [])):
        with pytest.raises(ValueError):
            db.apply_provider_model_refresh(p["id"], adds, sets)
        assert db.list_provider_models(p["id"]) == before


def test_refresh_for_an_unknown_provider_raises_and_writes_nothing(db):
    with pytest.raises(ValueError, match="unknown provider"):
        db.apply_provider_model_refresh("missing", [_add("x")], [])
    assert db.list_provider_models() == []
