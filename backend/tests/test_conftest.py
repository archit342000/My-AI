"""The shared two-user fixtures in backend/conftest.py."""
from flask import Flask, g

from backend.auth.context import current_user, current_user_id


def test_two_users_are_distinct_regular_users(two_users, user_a, user_b):
    assert two_users == (user_a, user_b)
    assert user_a["id"] != user_b["id"] and user_a["role"] == user_b["role"] == "user"


def test_login_as_sets_g_user_and_the_context_and_resets_it(login_as, user_a, user_b):
    app = Flask(__name__)
    seen = []

    @app.route("/who")
    def who():
        seen.append((g.user["id"], current_user_id()))
        return "ok"

    state = login_as(app, user_a)
    client = app.test_client()
    client.get("/who")
    assert seen == [(user_a["id"], user_a["id"])]
    assert current_user() is None
    login_as(app, user_b)  # switching users on the same app
    client.get("/who")
    assert seen[-1] == (user_b["id"], user_b["id"])
    assert state["user"] == user_b


def test_provider_db_is_a_temporary_database_and_leaves_data_dir_alone(provider_db, tmp_path):
    import os
    from backend import config
    before = set(os.listdir(config.DATA_DIR))
    provider = provider_db.create_provider("p", "openai", "https://example.test")
    assert provider_db.get_provider(provider["id"])["name"] == "p"
    assert (tmp_path / "providers_test.db").exists()
    assert set(os.listdir(config.DATA_DIR)) == before


def test_registry_lookup_is_a_miss_without_provider_db():
    from backend.providers import registry
    assert registry.resolve_routing_id("anything") is None
    from unittest.mock import Mock
    assert isinstance(registry.resolve_routing_id, Mock)


def test_registry_lookup_is_real_with_provider_db(provider_db):
    from backend.providers import registry
    provider = provider_db.create_provider("Acme", "openai", "https://api.acme.test/v1")
    provider_db.upsert_provider_model(provider["id"], "m1", 100, {})
    assert registry.resolve_routing_id("Acme/m1")[1]["model_id"] == "m1"
    assert registry.resolve_routing_id("nope") is None


def test_the_handler_model_check_is_a_noop_by_default():
    from unittest.mock import MagicMock
    import backend.chat.handler as handler
    assert isinstance(handler.ensure_model_available, MagicMock)


def test_the_handler_model_check_is_real_with_real_model_check(real_model_check):
    from unittest.mock import MagicMock
    import backend.chat.handler as handler
    assert not isinstance(handler.ensure_model_available, MagicMock)
