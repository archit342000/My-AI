"""The admin `/api/providers` API: CRUD for providers and models, write-only keys, admin-only access."""
import json
from unittest.mock import patch

import pytest
from flask import Flask

from backend.providers.router import providers_bp

SECRET = "s" * 40
KEY = "sk-distinctive-plaintext-key-0123456789"


@pytest.fixture
def app(provider_db, login_as, admin_a):
    flask_app = Flask(__name__)
    flask_app.register_blueprint(providers_bp, url_prefix="/api/providers")
    login_as(flask_app, admin_a)
    with patch("backend.config.PROVIDER_KEY_SECRET", SECRET):
        yield flask_app


@pytest.fixture
def client(app):
    return app.test_client()


def _create(client, name="OpenAI", kind="openai", base_url="https://api.openai.com", **extra):
    return client.post("/api/providers", json={"name": name, "kind": kind, "base_url": base_url, **extra})


def test_provider_crud(client):
    created = _create(client)
    assert created.status_code == 200
    provider = created.get_json()
    assert provider["name"] == "OpenAI" and provider["kind"] == "openai" and provider["enabled"] is True
    assert provider["has_key"] is False and provider["models"] == []
    pid = provider["id"]

    assert client.get("/api/providers").get_json()["providers"][0]["id"] == pid
    assert client.get("/api/providers/").status_code == 200
    assert client.get(f"/api/providers/{pid}").get_json()["name"] == "OpenAI"

    patched = client.patch(f"/api/providers/{pid}", json={"name": "Open", "base_url": "http://x.test", "enabled": False})
    assert patched.status_code == 200
    assert (patched.get_json()["name"], patched.get_json()["base_url"], patched.get_json()["enabled"]) == ("Open", "http://x.test", False)
    assert client.patch(f"/api/providers/{pid}", json={}).get_json()["name"] == "Open"

    assert client.delete(f"/api/providers/{pid}").get_json() == {"success": True}
    assert client.get(f"/api/providers/{pid}").status_code == 404
    assert client.delete(f"/api/providers/{pid}").status_code == 404
    assert client.patch(f"/api/providers/{pid}", json={"name": "z"}).status_code == 404


def test_model_crud_with_slash_ids_and_cascade(client):
    pid = _create(client, "Qwen").get_json()["id"]
    created = client.post(f"/api/providers/{pid}/models", json={"model_id": "org/model-x", "context_window": 1000,
                                                                  "capabilities": {"vision": True}})
    assert created.status_code == 200
    assert created.get_json()["model_id"] == "org/model-x" and created.get_json()["context_window"] == 1000
    assert client.get(f"/api/providers/{pid}/models").get_json()["models"][0]["model_id"] == "org/model-x"
    assert client.get(f"/api/providers/{pid}").get_json()["models"][0]["capabilities"] == {"vision": True}

    path = f"/api/providers/{pid}/models/org/model-x"
    assert client.patch(path, json={"enabled": False}).get_json()["enabled"] is False
    assert client.patch(path, json={"enabled": False}).get_json()["context_window"] == 1000   # absent field untouched
    assert client.patch(path, json={"context_window": None}).get_json()["context_window"] is None  # explicit null clears
    assert client.patch(path, json={"capabilities": {"tools": True}}).get_json()["capabilities"] == {"tools": True}
    assert client.patch(f"/api/providers/{pid}/models/nope", json={"enabled": True}).status_code == 404
    assert client.delete(path).get_json() == {"success": True}
    assert client.delete(path).status_code == 404

    client.post(f"/api/providers/{pid}/models", json={"model_id": "m2"})
    client.delete(f"/api/providers/{pid}")
    assert client.get(f"/api/providers/{pid}/models").status_code == 404


def test_unknown_provider_is_404_on_every_sub_route(client):
    assert client.get("/api/providers/nope/models").status_code == 404
    assert client.post("/api/providers/nope/models", json={"model_id": "m"}).status_code == 404
    assert client.put("/api/providers/nope/key", json={"key": KEY}).status_code == 404
    assert client.delete("/api/providers/nope/key").status_code == 404


def test_keys_are_set_and_cleared_only_through_the_key_route(client, provider_db):
    pid = _create(client).get_json()["id"]
    put = client.put(f"/api/providers/{pid}/key", json={"key": KEY})
    assert put.status_code == 200 and put.get_json()["has_key"] is True
    assert client.get(f"/api/providers/{pid}").get_json()["has_key"] is True
    assert client.get("/api/providers").get_json()["providers"][0]["has_key"] is True
    cleared = client.delete(f"/api/providers/{pid}/key")
    assert cleared.get_json()["has_key"] is False
    assert provider_db.get_provider_key_token(pid) is None


def test_a_key_never_appears_in_any_response_log_or_stored_row(client, provider_db):
    with patch("backend.providers.router.log_event") as router_log, patch("backend.database.wrapper.provider_ops.log_event") as db_log:
        pid = _create(client).get_json()["id"]
        responses = [client.put(f"/api/providers/{pid}/key", json={"key": KEY}),
                     client.get(f"/api/providers/{pid}"), client.get("/api/providers"),
                     client.put(f"/api/providers/{pid}/key", json={"key": KEY, "extra": 1}),
                     client.put(f"/api/providers/{pid}/key", json={"key": KEY + " space"}),
                     client.put(f"/api/providers/{pid}/key", json={"key": 5}),
                     client.delete(f"/api/providers/{pid}/key")]
        with patch("backend.config.PROVIDER_KEY_SECRET", ""):
            responses.append(client.put(f"/api/providers/{pid}/key", json={"key": KEY}))
    for response in responses:
        assert KEY not in response.get_data(as_text=True) and KEY not in str(response.headers)
    for call in [*router_log.call_args_list, *db_log.call_args_list]:
        assert KEY not in json.dumps(call.args, default=str)
    client.put(f"/api/providers/{pid}/key", json={"key": KEY})
    assert KEY not in provider_db.get_provider_key_token(pid)


def test_a_key_error_is_a_fixed_400(client):
    pid = _create(client).get_json()["id"]
    with patch("backend.config.PROVIDER_KEY_SECRET", ""):
        response = client.put(f"/api/providers/{pid}/key", json={"key": KEY})
    assert response.status_code == 400
    assert response.get_json() == {"error": "The key was rejected or key encryption is not set up."}
    assert client.put(f"/api/providers/{pid}/key", json={"key": "has space"}).status_code == 400
    assert client.put(f"/api/providers/{pid}/key", json={"key": ""}).status_code == 400


@pytest.mark.parametrize("method", ["post", "patch"])
def test_a_key_or_unknown_field_in_a_create_or_patch_is_a_400(method, client):
    pid = _create(client, "Other").get_json()["id"]
    base = {"name": "N", "kind": "openai", "base_url": "https://x.test"} if method == "post" else {"name": "N2"}
    url = "/api/providers" if method == "post" else f"/api/providers/{pid}"
    for extra in ({"key": KEY}, {"api_key": KEY}, {"surprise": 1}):
        response = getattr(client, method)(url, json={**base, **extra})
        assert response.status_code == 400
        assert response.get_json() == {"error": "Invalid request. Check the field names and values."}
        assert KEY not in response.get_data(as_text=True)
    assert client.get(f"/api/providers/{pid}").get_json()["has_key"] is False


def test_kind_cannot_be_patched(client):
    pid = _create(client).get_json()["id"]
    assert client.patch(f"/api/providers/{pid}", json={"kind": "anthropic"}).status_code == 400
    assert client.get(f"/api/providers/{pid}").get_json()["kind"] == "openai"


def test_bad_types_and_values_give_fixed_400s_without_the_input(client):
    secret_text = "do-not-echo-me"
    for body in ({"name": 5, "kind": "openai", "base_url": "https://x.test"},
                 {"name": "n", "kind": "openai", "base_url": "https://x.test", "enabled": "yes"},
                 {"name": "n", "kind": "gemini", "base_url": "https://x.test"},
                 {"name": "n/slash", "kind": "openai", "base_url": "https://x.test"},
                 {"name": "n", "kind": "openai", "base_url": secret_text}):
        response = client.post("/api/providers", json=body)
        assert response.status_code == 400 and secret_text not in response.get_data(as_text=True)
        assert "error" in response.get_json() and "ValueError" not in response.get_data(as_text=True)
    pid = _create(client, "Ok").get_json()["id"]
    for body in ({"model_id": 5}, {"model_id": "m", "context_window": 0}, {"model_id": "m", "context_window": True},
                 {"model_id": "m", "capabilities": {"vision": "yes"}}, {"model_id": "  "}, {"model_id": "m", "enabled": 1}):
        assert client.post(f"/api/providers/{pid}/models", json=body).status_code == 400
    assert client.post("/api/providers", data="not json").status_code == 400
    assert client.post("/api/providers", json=[1]).status_code == 400


def test_name_conflicts_are_409(client):
    _create(client, "OpenAI")
    assert _create(client, "openai").status_code == 409                         # any case
    assert _create(client, "llamacpp", kind="openai").status_code == 409          # reserved name
    assert _create(client, "LlamaCpp", kind="anthropic").status_code == 409
    assert _create(client, "llamacpp", kind="llamacpp", base_url="http://proxy").status_code == 200
    assert _create(client, "second", kind="llamacpp", base_url="http://proxy").status_code == 409  # one llama.cpp provider
    other = _create(client, "Other").get_json()["id"]
    assert client.patch(f"/api/providers/{other}", json={"name": "OPENAI"}).status_code == 409
    assert client.patch(f"/api/providers/{other}", json={"name": "llamacpp"}).status_code == 409
    assert client.patch(f"/api/providers/{other}", json={"name": "Other"}).status_code == 200  # its own name is fine


def test_model_conflicts_are_409(client):
    llama = _create(client, "llamacpp", kind="llamacpp", base_url="http://proxy").get_json()["id"]
    qwen = _create(client, "Qwen").get_json()["id"]
    assert client.post(f"/api/providers/{llama}/models", json={"model_id": "Qwen/x"}).status_code == 200
    assert client.post(f"/api/providers/{llama}/models", json={"model_id": "Qwen/x"}).status_code == 409   # existing id
    assert client.post(f"/api/providers/{qwen}/models", json={"model_id": "x"}).status_code == 409         # routing id Qwen/x
    assert client.post(f"/api/providers/{qwen}/models", json={"model_id": "y"}).status_code == 200
    assert client.post(f"/api/providers/{llama}/models", json={"model_id": "Qwen/y"}).status_code == 409  # bare id vs Qwen/y
    third = _create(client, "Third").get_json()["id"]
    client.post(f"/api/providers/{third}/models", json={"model_id": "x"})
    assert client.patch(f"/api/providers/{third}", json={"name": "Qwen"}).status_code == 409               # rename would collide
    assert client.get(f"/api/providers/{third}").get_json()["name"] == "Third"
    assert client.patch(f"/api/providers/{third}", json={"name": "Fourth"}).status_code == 200


def test_every_route_and_method_is_403_for_a_user(app, login_as, user_a, provider_db):
    pid = provider_db.create_provider("p", "openai", "https://x.test")["id"]
    login_as(app, user_a)
    client = app.test_client()
    rules = [r for r in app.url_map.iter_rules() if r.endpoint.startswith("providers.")]
    assert len(rules) >= 10
    with patch("backend.providers.router.set_provider_key") as set_key, patch("backend.providers.router.clear_provider_key") as clear_key:
        for rule in rules:
            url = rule.rule.replace("<provider_id>", pid).replace("<path:model_id>", "m")
            for method in rule.methods - {"HEAD", "OPTIONS"}:
                response = client.open(url, method=method, json={"key": KEY, "name": "x"})
                assert response.status_code == 403, (method, url)
                assert response.get_json() == {"error": "Forbidden"}
        set_key.assert_not_called()
        clear_key.assert_not_called()
    assert provider_db.list_providers()[0]["name"] == "p" and len(provider_db.list_providers()) == 1


def test_bad_patch_values_give_fixed_400s_without_the_input(client):
    pid = _create(client).get_json()["id"]
    client.post(f"/api/providers/{pid}/models", json={"model_id": "m"})
    echo = "do-not-echo-me"
    for body in ({"base_url": echo}, {"name": "has/slash"}, {"name": 5}, {"enabled": "yes"}):
        response = client.patch(f"/api/providers/{pid}", json=body)
        assert response.status_code == 400 and echo not in response.get_data(as_text=True)
    for body in ({"context_window": 0}, {"context_window": "x"}, {"capabilities": {"vision": "y"}}):
        response = client.patch(f"/api/providers/{pid}/models/m", json=body)
        assert response.status_code == 400
    assert client.patch(f"/api/providers/{pid}", json={"base_url": echo}).get_json() == {"error": "Invalid provider settings. Check the name, address and model values."}


def test_a_padded_duplicate_name_is_a_409_not_a_400(client):
    _create(client, "OpenAI")
    assert _create(client, " openai ").status_code == 409
    assert _create(client, " llamacpp ", kind="openai").status_code == 409
    other = _create(client, "Other").get_json()["id"]
    assert client.patch(f"/api/providers/{other}", json={"name": " OPENAI "}).status_code == 409
    assert client.patch(f"/api/providers/{other}", json={"name": " Renamed "}).get_json()["name"] == "Renamed"
