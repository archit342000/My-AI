import copy
import re
import pytest
import os
import json
import requests as requests_lib
from unittest.mock import patch, MagicMock, mock_open
from flask import Flask

# Import the models package
from backend.error_handling import ProviderError
from backend.providers.registry import seed_llamacpp_provider
from backend.models import (
    ensure_model_available,
    models_bp,
    load_model_config,
    get_embedding_model,
    get_research_main_model,
    get_research_vision_model,
    get_general_text_model,
    get_general_vision_model,
    get_general_vision2_model,
    get_general_coder_model,
    get_model_metadata,
)
import backend.models

@pytest.fixture(autouse=True)
def reset_caching():
    """Reset cached config before each test."""
    backend.models._cached_config = None
    yield
    backend.models._cached_config = None

@pytest.fixture
def test_app(login_as, admin_a):
    """A minimal Flask app with the models blueprint, logged in as an admin (users are tested with `login_as(test_app, user_b)`)."""
    app = Flask(__name__)
    app.register_blueprint(models_bp, url_prefix='/api/models')
    login_as(app, admin_a)
    return app

@pytest.fixture
def client(test_app):
    return test_app.test_client()

# -------------------------------------------------------------------------
# Test Config Helpers & Caching / Fallback
# -------------------------------------------------------------------------

@patch("backend.models.requests.get")
def test_load_model_config_from_proxy(mock_get):
    """Test successful dynamic loading from the external proxy."""
    mock_response = MagicMock()
    mock_response.json.return_value = {
        "embedding": "proxy_embedding_model",
        "research": {"main": "proxy_research_main"},
        "general": {"text": "proxy_general_text"}
    }
    mock_get.return_value = mock_response

    config = load_model_config()
    assert config["embedding"] == "proxy_embedding_model"
    assert config["research"]["main"] == "proxy_research_main"
    assert config["general"]["text"] == "proxy_general_text"
    
    # Assert requests.get was called
    mock_get.assert_called_once_with(f"{backend.models.PROXY_URL}/api/models/config", timeout=5)

@patch("backend.models.requests.get")
def test_load_model_config_caching(mock_get):
    """Test that dynamic loading is cached and doesn't repeat requests."""
    mock_response = MagicMock()
    mock_response.json.return_value = {"embedding": "proxy_embedding_model"}
    mock_get.return_value = mock_response

    # Load first time
    config1 = load_model_config()
    # Load second time
    config2 = load_model_config()

    assert config1 == config2
    # requests.get should be called exactly once due to caching
    mock_get.assert_called_once()

@patch("backend.models.requests.get")
def test_load_model_config_local_fallback(mock_get):
    """Test robust local fallback to config.json when proxy is offline."""
    # Force requests to fail
    mock_get.side_effect = Exception("Proxy offline")

    dummy_local_config = {
        "embedding": "fallback_embedding_model",
        "research": {"main": "fallback_research_main"},
        "general": {
            "text": "fallback_general_text",
            "vision": "fallback_general_vision",
            "vision2": "fallback_general_vision2",
            "coder": "fallback_general_coder"
        }
    }
    
    # Mock builtins open to read dummy_local_config
    with patch("builtins.open", mock_open(read_data=json.dumps(dummy_local_config))):
        config = load_model_config()
        
    assert config["embedding"] == "fallback_embedding_model"
    assert config["research"]["main"] == "fallback_research_main"
    assert config["general"]["text"] == "fallback_general_text"

# -------------------------------------------------------------------------
# Test Helper Functions
# -------------------------------------------------------------------------

@patch("backend.models.load_model_config")
def test_get_model_helpers(mock_load_cfg):
    dummy_config = {
        "embedding": "emb_model",
        "research": {
            "main": "res_main_model",
            "vision": "res_vision_model"
        },
        "general": {
            "text": "gen_text_model",
            "vision": "gen_vision_model",
            "vision2": "gen_vision2_model",
            "coder": "gen_coder_model"
        }
    }
    mock_load_cfg.return_value = dummy_config

    assert get_embedding_model() == "emb_model"
    assert get_research_main_model() == "res_main_model"
    assert get_research_vision_model() == "res_vision_model"
    assert get_general_text_model() == "gen_text_model"
    assert get_general_vision_model() == "gen_vision_model"
    assert get_general_vision2_model() == "gen_vision2_model"
    assert get_general_coder_model() == "gen_coder_model"

@patch("backend.models.load_model_config")
def test_get_research_vision_model_fallback(mock_load_cfg):
    """Test research vision model fallbacks to general vision model when not explicitly declared."""
    dummy_config = {
        "research": {
            "main": "res_main_model"
        },
        "general": {
            "vision": "gen_vision_fallback_model"
        }
    }
    mock_load_cfg.return_value = dummy_config
    assert get_research_vision_model() == "gen_vision_fallback_model"

# -------------------------------------------------------------------------
# Test Model Metadata Matching
# -------------------------------------------------------------------------

@patch("backend.models.load_model_config")
def test_get_model_metadata(mock_load_cfg):
    dummy_config = {
        "model_metadata": {
            "model_A": {"context_window": 100, "tokenizer": "tokenizer_A"},
            "model_B": {"context_window": 200, "tokenizer": "tokenizer_B"}
        }
    }
    mock_load_cfg.return_value = dummy_config

    # Exact match
    meta = get_model_metadata("model_A")
    assert meta["context_window"] == 100

    # case-insensitive match
    meta_case = get_model_metadata("MODEL_b")
    assert meta_case["context_window"] == 200

    # Tokenizer match
    meta_tok = get_model_metadata("tokenizer_A")
    assert meta_tok["context_window"] == 100

    # Mapped HF name match
    # HF name "Qwen/Qwen3.6-35B-A3B" maps to "Qwen/Qwen3.6-35B-A3B-UD-Q4_K_XL"
    dummy_config_mapped = {
        "model_metadata": {
            "Qwen/Qwen3.6-35B-A3B-UD-Q4_K_XL": {"context_window": 500}
        }
    }
    mock_load_cfg.return_value = dummy_config_mapped
    meta_mapped = get_model_metadata("Qwen/Qwen3.6-35B-A3B")
    assert meta_mapped["context_window"] == 500

    # Missing model metadata should raise ValueError
    with pytest.raises(ValueError, match="Model metadata not found"):
        get_model_metadata("non_existent_model")

# -------------------------------------------------------------------------
# Test Flask Pass-Through Routing
# -------------------------------------------------------------------------

@patch("backend.models.requests.request")
def test_pass_through_streaming_proxy(mock_req, client):
    """Test standard chunk-by-chunk stream pass-through routing."""
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.headers = {"Content-Type": "text/event-stream"}
    # Mock chunk generator
    mock_response.iter_content.return_value = [b"data: chunk1\n\n", b"data: chunk2\n\n"]
    mock_req.return_value = mock_response

    response = client.post("/api/models/v1/chat/completions", json={"model": "model_x"})
    
    assert response.status_code == 200
    assert response.headers.get("Content-Type") == "text/event-stream"
    assert response.data == b"data: chunk1\n\ndata: chunk2\n\n"
    
    mock_req.assert_called_once()
    args, kwargs = mock_req.call_args
    assert kwargs["stream"] is True

def test_proxy_url_dynamic_resolution():
    """Test that accessing PROXY_URL dynamically reflects changes in config.AI_PROXY_URL."""
    from backend import config
    import backend.models

    original_url = config.AI_PROXY_URL
    try:
        config.AI_PROXY_URL = "http://temp-proxy-1"
        assert backend.models.PROXY_URL == "http://temp-proxy-1"

        config.AI_PROXY_URL = "http://temp-proxy-2/"
        assert backend.models.PROXY_URL == "http://temp-proxy-2"
    finally:
        config.AI_PROXY_URL = original_url

@patch("backend.models.requests.get")
@patch("builtins.open")
def test_load_model_config_ultimate_fallback(mock_file, mock_get):
    """Test that load_model_config returns the hardcoded default config when proxy and file open both fail."""
    mock_get.side_effect = Exception("Proxy error")
    mock_file.side_effect = FileNotFoundError("File not found")

    config_data = load_model_config()
    assert config_data == backend.models.DEFAULT_HARDCODED_CONFIG
    assert config_data["embedding"] == "embeddinggemma/embeddinggemma-300M-Q8_0"


@patch("backend.models.requests.request")
def test_pass_through_trailing_and_non_trailing_slashes(mock_req, client):
    """Non-list paths forward with and without a trailing slash (the list root is `list_models`, tested below)."""
    with patch("backend.config.AI_PROXY_URL", "http://localhost:5001"):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.headers = {"Content-Type": "application/json"}
        mock_response.iter_content.return_value = [b'{"success": true}']
        mock_req.return_value = mock_response

        response = client.get("/api/models/v1")
        assert response.status_code == 200
        assert response.json == {"success": True}
        _, kwargs = mock_req.call_args_list[-1]
        assert kwargs["url"] == "http://localhost:5001/api/models/v1"

        # The root paths still forward their non-GET methods (admin only).
        for path in ("/api/models", "/api/models/"):
            assert client.post(path, json={}).status_code == 200
            _, kwargs = mock_req.call_args_list[-1]
            assert kwargs["url"] == "http://localhost:5001/api/models/"


@pytest.mark.parametrize("method,path", [("post", "/api/models/load"), ("put", "/api/models/x"), ("delete", "/api/models/x"),
                                          ("post", "/api/models/unload"), ("options", "/api/models/load")])
@patch("backend.models.requests.request")
def test_model_changes_are_403_for_a_user_and_nothing_is_forwarded(mock_req, method, path, test_app, login_as, user_b):
    login_as(test_app, user_b)
    response = getattr(test_app.test_client(), method)(path, json={"model": "m"})
    assert response.status_code == 403
    mock_req.assert_not_called()  # no load, unload or any other call reaches the proxy


@patch("backend.models.requests.request")
def test_other_get_paths_stay_open_to_a_user_and_identity_headers_are_not_forwarded(mock_req, test_app, login_as, user_b):
    mock_response = MagicMock()
    mock_response.iter_content.return_value = [b"[]"]
    mock_response.status_code = 200
    mock_response.headers = {"Content-Type": "application/json"}
    mock_req.return_value = mock_response
    login_as(test_app, user_b)
    response = test_app.test_client().get("/api/models/config", headers={
        "Cf-Access-Jwt-Assertion": "jwt-token", "Cookie": "CF_Authorization=abc", "Authorization": "Bearer secret",
        "X-Custom": "kept", "Accept": "application/json"})
    assert response.status_code == 200
    forwarded = {k.lower(): v for k, v in mock_req.call_args.kwargs["headers"].items()}
    assert not {"cf-access-jwt-assertion", "cookie", "authorization", "host"} & set(forwarded)
    assert forwarded["x-custom"] == "kept" and forwarded["accept"] == "application/json"


@patch("backend.models.requests.request")
def test_the_admin_can_still_change_models_and_headers_are_stripped_for_every_method(mock_req, test_app):
    mock_response = MagicMock()
    mock_response.iter_content.return_value = [b"ok"]
    mock_response.status_code = 200
    mock_response.headers = {}
    mock_req.return_value = mock_response
    response = test_app.test_client().post("/api/models/load", json={"model": "m"}, headers={"Cookie": "CF_Authorization=abc", "CF-ACCESS-JWT-ASSERTION": "t"})
    assert response.status_code == 200
    forwarded = {k.lower() for k in mock_req.call_args.kwargs["headers"]}
    assert "cookie" not in forwarded and "cf-access-jwt-assertion" not in forwarded



# -------------------------------------------------------------------------
# GET /api/models: the aggregate list and its contract
# -------------------------------------------------------------------------

FIXTURE_PATH = os.path.join(os.path.dirname(__file__), "..", "..", "..", "tests", "fixtures", "models_response.json")
LLAMA_QWEN = "Qwen/Qwen3.6-35B-A3B-UD-Q4_K_XL"
LLAMA_NEMOTRON = "NVIDIA/NVIDIA-Nemotron-3-Nano-30B-A3B-UD-Q4_K_XL"
LLAMA_EMBEDDING = "embeddinggemma/embeddinggemma-300M-Q8_0"
HEX32 = re.compile(r"^[0-9a-f]{32}$")


def _live_response(rows, status=200):
    response = MagicMock()
    response.status_code = status
    response.json.return_value = rows
    return response


def _live(statuses):
    return _live_response({"data": [{"id": k, "status": {"value": v}} for k, v in statuses.items()]})


def _fill_registry(db):
    """The registry behind tests/fixtures/models_response.json."""
    llama = db.create_provider("llamacpp", "llamacpp", "http://proxy:5001")
    db.upsert_provider_model(llama["id"], LLAMA_QWEN, 262144, {"vision": True, "tools": True})
    db.upsert_provider_model(llama["id"], LLAMA_NEMOTRON, 1048576, {"tools": True})
    db.upsert_provider_model(llama["id"], LLAMA_EMBEDDING, None, {"embedding": True})
    openai = db.create_provider("OpenAI", "openai", "https://api.openai.com")
    db.upsert_provider_model(openai["id"], "gpt-5", 400000, {"vision": True, "tools": True})
    anthropic = db.create_provider("Anthropic", "anthropic", "https://api.anthropic.com")
    db.upsert_provider_model(anthropic["id"], "claude-sonnet-4-5", 200000, {"vision": True, "tools": True, "thinking": True})
    return llama, openai, anthropic


KINDS = {"llamacpp", "openai", "anthropic"}
STATUSES = {"loaded", "loading", "unloaded", "available"}


def check_models_response(body):
    """The contract of docs/standards/api.md: raises AssertionError on any deviation."""
    assert set(body) == {"data"} and isinstance(body["data"], list)
    seen = set()
    for entry in body["data"]:
        assert set(entry) == {"id", "object", "provider", "model", "context_window", "capabilities", "status"}
        assert entry["object"] == "model"
        provider = entry["provider"]
        assert set(provider) == {"id", "name", "kind"} and HEX32.match(provider["id"]) and provider["kind"] in KINDS
        assert isinstance(entry["id"], str) and isinstance(entry["model"], str) and entry["model"]
        assert entry["id"] == (entry["model"] if provider["kind"] == "llamacpp" else f"{provider['name']}/{entry['model']}")
        assert entry["id"] not in seen
        seen.add(entry["id"])
        window = entry["context_window"]
        assert window is None or (isinstance(window, int) and not isinstance(window, bool) and window > 0)
        caps = entry["capabilities"]
        assert {"vision", "tools", "thinking"} <= set(caps) <= {"vision", "tools", "thinking", "embedding"}
        assert all(v is True or v is False for v in caps.values())
        assert "embedding" not in caps or caps["embedding"] is True
        assert set(entry["status"]) == {"value"} and entry["status"]["value"] in STATUSES
        assert (entry["status"]["value"] == "available") == (provider["kind"] != "llamacpp")
    text = json.dumps(body).lower()
    assert not any(word in text for word in ("api_key", "\"key\"", "key_encrypted", "has_key", "base_url", "secret"))


def _fixture():
    with open(FIXTURE_PATH, encoding="utf-8") as f:
        return json.load(f)


def _with_fixture_provider_ids(body, llama, openai, anthropic):
    """Swap the generated provider ids for the fixture's, after checking they are 32-hex strings."""
    fixture = {e["provider"]["name"]: e["provider"]["id"] for e in _fixture()["data"]}
    mapping = {llama["id"]: fixture["llamacpp"], openai["id"]: fixture["OpenAI"], anthropic["id"]: fixture["Anthropic"]}
    for entry in body["data"]:
        assert HEX32.match(entry["provider"]["id"])
        entry["provider"]["id"] = mapping[entry["provider"]["id"]]
    return body


@pytest.fixture
def registry_app(provider_db, login_as, admin_a):
    app = Flask(__name__)
    app.register_blueprint(models_bp, url_prefix='/api/models')
    login_as(app, admin_a)
    return app


def _proxy_config():
    with open(os.path.join(os.path.dirname(__file__), "..", "..", "..", "inference_proxy", "config.json"), encoding="utf-8") as f:
        return json.load(f)


def _get(app, path="/api/models", live=None, user=None, login_as=None):
    if user is not None:
        login_as(app, user)
    with patch("backend.models.requests.get", return_value=live if live is not None else _live({})) as mock_get, \
         patch("backend.models.load_model_config", return_value=_proxy_config()):
        response = app.test_client().get(path)
    return response, mock_get


def test_the_list_equals_the_contract_fixture_exactly(registry_app, provider_db):
    providers = _fill_registry(provider_db)
    response, _ = _get(registry_app, live=_live({LLAMA_QWEN: "loaded", LLAMA_NEMOTRON: "unloaded"}))
    assert response.status_code == 200
    body = _with_fixture_provider_ids(response.get_json(), *providers)
    assert body == _fixture()
    check_models_response(body)


def test_the_contract_checker_accepts_the_fixture_and_rejects_mutations():
    check_models_response(_fixture())

    def mutate(change):
        body = copy.deepcopy(_fixture())
        change(body)
        with pytest.raises(AssertionError):
            check_models_response(body)

    mutate(lambda b: b["data"][0].pop("context_window"))
    mutate(lambda b: b["data"][1]["status"].update(value="running"))
    mutate(lambda b: b["data"][3]["provider"].update(kind="gemini"))
    mutate(lambda b: b.update(extra=1))
    mutate(lambda b: b["data"][4].update(id="gpt-5"))                      # bare id on an openai entry
    mutate(lambda b: b["data"][0]["capabilities"].update(vision="yes"))
    mutate(lambda b: b["data"][4]["provider"].update(key="sk-123"))
    mutate(lambda b: b["data"][4].update(has_key=True))
    mutate(lambda b: b["data"].append(copy.deepcopy(b["data"][0])))        # duplicate id


@pytest.mark.parametrize("path", ["/api/models", "/api/models/"])
def test_every_signed_in_user_gets_the_aggregate(path, registry_app, provider_db, login_as, admin_a, user_a):
    _fill_registry(provider_db)
    for user in (admin_a, user_a):
        response, _ = _get(registry_app, path, live=_live({LLAMA_QWEN: "loaded"}), user=user, login_as=login_as)
        assert response.status_code == 200
        check_models_response(response.get_json())


def test_a_stored_key_never_appears_in_the_list(registry_app, provider_db):
    _, openai, _ = _fill_registry(provider_db)
    token = "v1." + "A" * 60
    provider_db.set_provider_key_token(openai["id"], token)
    response, _ = _get(registry_app, live=_live({}))
    assert token not in response.get_data(as_text=True) and "has_key" not in response.get_data(as_text=True)
    check_models_response(response.get_json())


@pytest.mark.parametrize("proxy_url", ["http://proxy:5001", "http://proxy:5001/"])
def test_the_live_status_is_read_once_with_the_timeout(proxy_url, registry_app, provider_db):
    _fill_registry(provider_db)
    with patch("backend.config.AI_PROXY_URL", proxy_url):
        _, mock_get = _get(registry_app, live=_live({}))
    mock_get.assert_called_once_with("http://proxy:5001/api/models/", timeout=5)


def test_live_status_is_merged_into_llamacpp_entries_only(registry_app, provider_db):
    _fill_registry(provider_db)
    response, _ = _get(registry_app, live=_live({LLAMA_QWEN: "loading", LLAMA_NEMOTRON: "loaded", "OpenAI/gpt-5": "loaded"}))
    statuses = {e["id"]: e["status"]["value"] for e in response.get_json()["data"]}
    assert statuses[LLAMA_QWEN] == "loading" and statuses[LLAMA_NEMOTRON] == "loaded"
    assert statuses[LLAMA_EMBEDDING] == "unloaded" and statuses["OpenAI/gpt-5"] == "available"
    assert "OpenAI/gpt-5" in statuses and len(statuses) == 5


def test_a_live_only_model_is_listed_with_its_bare_id_and_config_metadata(registry_app, provider_db):
    llama, _, _ = _fill_registry(provider_db)
    new = "Qwen/Qwen3.5-122B-A10B-UD-Q2_K_XL"  # in inference_proxy/config.json model_metadata, not in the registry
    response, _ = _get(registry_app, live=_live({new: "loaded", "brand/new-gguf": "unloaded"}))
    by_id = {e["id"]: e for e in response.get_json()["data"]}
    assert by_id[new]["provider"]["id"] == llama["id"] and by_id[new]["model"] == new
    assert by_id[new]["context_window"] == 262144 and by_id[new]["status"]["value"] == "loaded"
    assert by_id[new]["capabilities"] == {"vision": False, "tools": False, "thinking": False}
    assert by_id["brand/new-gguf"]["context_window"] is None
    check_models_response(response.get_json())


def test_a_registry_model_shadows_the_live_one(registry_app, provider_db):
    llama, _, _ = _fill_registry(provider_db)
    provider_db.update_provider_model(llama["id"], LLAMA_QWEN, context_window=111, capabilities={"thinking": True})
    response, _ = _get(registry_app, live=_live({LLAMA_QWEN: "loaded"}))
    entries = [e for e in response.get_json()["data"] if e["id"] == LLAMA_QWEN]
    assert len(entries) == 1
    assert entries[0]["context_window"] == 111 and entries[0]["capabilities"]["thinking"] is True
    assert entries[0]["capabilities"]["vision"] is False  # the registry's capabilities, not the config's


@pytest.mark.parametrize("failure", [
    {"side_effect": requests_lib.ConnectionError("down")},
    {"side_effect": requests_lib.Timeout("slow")},
    {"return_value": _live_response({"data": []}, status=502)},
    {"return_value": _live_response(None)},
    {"return_value": _live_response({"nodata": 1})},
    {"return_value": _live_response({"data": "x"})},
])
def test_live_server_down_still_lists_the_registry_as_unloaded_and_logs(failure, registry_app, provider_db):
    _fill_registry(provider_db)
    with patch("backend.models.requests.get", **failure), patch("backend.models.log_event") as logged, \
         patch("backend.models.load_model_config", return_value={}):
        response = registry_app.test_client().get("/api/models")
    assert response.status_code == 200
    entries = response.get_json()["data"]
    assert len(entries) == 5
    assert {e["status"]["value"] for e in entries if e["provider"]["kind"] == "llamacpp"} == {"unloaded"}
    assert logged.call_args.args[0] == "model_list_live_status_failed"
    assert "error_detail" in logged.call_args.args[1]


def test_a_live_body_that_is_not_json_is_a_logged_degrade(registry_app, provider_db):
    _fill_registry(provider_db)
    bad = _live_response(None)
    bad.json.side_effect = ValueError("not json")
    with patch("backend.models.requests.get", return_value=bad), patch("backend.models.log_event") as logged, \
         patch("backend.models.load_model_config", return_value={}):
        response = registry_app.test_client().get("/api/models")
    assert response.status_code == 200
    assert logged.call_args.args[0] == "model_list_live_status_failed"


def test_live_entries_without_a_status_or_with_a_wrong_one_count_as_unloaded_and_are_logged(registry_app, provider_db):
    _fill_registry(provider_db)
    live = _live_response({"data": [
        {"id": LLAMA_QWEN},                                      # no status
        {"id": LLAMA_NEMOTRON, "status": {"value": "exploded"}},  # outside the set
        {"status": {"value": "loaded"}},                         # no id
        "junk",
    ]})
    with patch("backend.models.requests.get", return_value=live), patch("backend.models.log_event") as logged, \
         patch("backend.models.load_model_config", return_value={}):
        response = registry_app.test_client().get("/api/models")
    statuses = {e["id"]: e["status"]["value"] for e in response.get_json()["data"]}
    assert statuses[LLAMA_QWEN] == statuses[LLAMA_NEMOTRON] == "unloaded" and len(statuses) == 5
    events = [c.args[0] for c in logged.call_args_list]
    assert events.count("model_list_live_status_unknown") == 2 and events.count("model_list_live_status_skipped") == 2


def test_the_list_is_empty_for_an_empty_registry(registry_app):
    response, _ = _get(registry_app, live=_live({"x": "loaded"}))
    assert response.get_json() == {"data": []}


def test_load_and_unload_and_other_paths_are_unchanged(registry_app, login_as, user_b):
    with patch("backend.models.requests.request") as mock_req:
        mock_req.return_value = MagicMock(status_code=200, headers={}, **{"iter_content.return_value": [b"ok"]})
        client = registry_app.test_client()
        for path in ("/api/models/load", "/api/models/unload"):
            assert client.post(path, json={"model": "m"}).status_code == 200
        assert client.get("/api/models/v1").status_code == 200
        assert client.get("/api/models/config").status_code == 200
        assert mock_req.call_count == 4
        login_as(registry_app, user_b)
        mock_req.reset_mock()
        assert client.post("/api/models/load", json={"model": "m"}).status_code == 403
        assert client.post("/api/models/unload", json={"model": "m"}).status_code == 403
        assert client.post("/api/models", json={}).status_code == 403
        mock_req.assert_not_called()


def test_exactly_one_rule_answers_each_method_on_the_list_root(test_app):
    adapter = test_app.url_map.bind("localhost")
    for path in ("/api/models", "/api/models/"):
        for method in ("GET", "HEAD", "OPTIONS"):
            endpoint, _ = adapter.match(path, method=method)
            assert endpoint in ("models.list_models", "models.list_models_slash")
        for method in ("POST", "PUT", "DELETE"):
            endpoint, _ = adapter.match(path, method=method)
            assert endpoint in ("models.pass_through", "models.pass_through_slash")


@patch("backend.models.requests.request")
def test_options_on_the_list_root_is_answered_by_the_list_route_for_everyone(mock_req, test_app, login_as, user_b):
    login_as(test_app, user_b)
    for path in ("/api/models", "/api/models/"):
        response = test_app.test_client().options(path)
        assert response.status_code == 200 and "GET" in response.headers["Allow"]
    mock_req.assert_not_called()


def test_docs_name_the_contract_fixture():
    api_doc = os.path.join(os.path.dirname(__file__), "..", "..", "..", "docs", "standards", "api.md")
    with open(api_doc, encoding="utf-8") as f:
        assert "tests/fixtures/models_response.json" in f.read()


def test_the_proxy_is_not_called_without_an_enabled_llamacpp_provider(registry_app, provider_db):
    openai = provider_db.create_provider("OpenAI", "openai", "https://o.test")
    provider_db.upsert_provider_model(openai["id"], "gpt", 1, {})
    response, mock_get = _get(registry_app, live=_live({"x": "loaded"}))
    assert [e["id"] for e in response.get_json()["data"]] == ["OpenAI/gpt"]
    mock_get.assert_not_called()


# -------------------------------------------------------------------------
# Registry windows in get_model_metadata
# -------------------------------------------------------------------------

REAL_CONFIG = os.path.join(os.path.dirname(__file__), "..", "..", "..", "inference_proxy", "config.json")


def _provider(db, name, kind, models):
    provider = db.create_provider(name, kind, "http://p.test")
    for model_id, window, caps in models:
        db.upsert_provider_model(provider["id"], model_id, window, caps)
    return provider


def test_an_openai_registry_model_gets_its_window_and_an_estimate_marker(provider_db):
    _provider(provider_db, "OpenAI", "openai", [("gpt-x", 128000, {})])
    assert get_model_metadata("OpenAI/gpt-x") == {"context_window": 128000, "approximate_tokens": True}


def test_a_registry_model_without_a_window_raises_so_compaction_skips(provider_db):
    _provider(provider_db, "OpenAI", "openai", [("gpt-x", None, {})])
    with pytest.raises(ValueError):
        get_model_metadata("OpenAI/gpt-x")


def test_a_llamacpp_registry_window_wins_and_the_config_tokenizer_is_kept(provider_db):
    cfg = {"model_metadata": {"m": {"context_window": 1000, "tokenizer": "org/tok"}}}
    _provider(provider_db, "llamacpp", "llamacpp", [("m", 2000, {})])
    with patch("backend.models.load_model_config", return_value=cfg):
        assert get_model_metadata("m") == {"context_window": 2000, "tokenizer": "org/tok"}


def test_a_llamacpp_model_without_a_window_returns_the_config_values(provider_db):
    cfg = {"model_metadata": {"m": {"context_window": 1000, "tokenizer": "org/tok"}}}
    _provider(provider_db, "llamacpp", "llamacpp", [("m", None, {})])
    with patch("backend.models.load_model_config", return_value=cfg):
        assert get_model_metadata("m") == {"context_window": 1000, "tokenizer": "org/tok"}


def test_every_seeded_llamacpp_model_resolves_like_the_config_path(provider_db):
    with open(REAL_CONFIG, encoding="utf-8") as f:
        cfg = json.load(f)
    seed_llamacpp_provider(cfg)
    with patch("backend.models.load_model_config", return_value=cfg):
        seeded = [m["model_id"] for m in provider_db.list_provider_models()]
        compared = 0
        for model_id in seeded:
            if model_id not in cfg["model_metadata"]:
                continue
            assert get_model_metadata(model_id) == backend.models._config_model_metadata(model_id)
            compared += 1
    assert compared >= 1


def test_an_admin_added_llamacpp_model_without_config_gets_the_window_and_the_marker(provider_db):
    _provider(provider_db, "llamacpp", "llamacpp", [("new", 4096, {})])
    with patch("backend.models.load_model_config", return_value={"model_metadata": {}}):
        assert get_model_metadata("new") == {"context_window": 4096, "approximate_tokens": True}


def test_a_disabled_registry_model_and_an_unregistered_id_use_the_config_path(provider_db):
    cfg = {"model_metadata": {"m": {"context_window": 1000, "tokenizer": "t"}}}
    provider = _provider(provider_db, "llamacpp", "llamacpp", [("m", 2000, {}), ("off", 5, {})])
    provider_db.update_provider_model(provider["id"], "m", enabled=False)
    with patch("backend.models.load_model_config", return_value=cfg):
        assert get_model_metadata("m") == {"context_window": 1000, "tokenizer": "t"}
        with pytest.raises(ValueError):
            get_model_metadata("off-not-in-config")


# -------------------------------------------------------------------------
# ensure_model_available
# -------------------------------------------------------------------------

@pytest.mark.parametrize("model", [None, "", "   ", 7])
def test_no_model_gives_the_no_model_sentence(model):
    with pytest.raises(ProviderError) as e:
        ensure_model_available(model)
    assert e.value.message == "No model is selected for this chat. Pick a model and try again."
    assert e.value.retryable is False


def test_an_enabled_registry_model_is_available_without_asking_the_live_list(provider_db):
    _provider(provider_db, "OpenAI", "openai", [("gpt-x", 1, {})])
    with patch("backend.models._live_llamacpp_status") as live:
        ensure_model_available("OpenAI/gpt-x")
    live.assert_not_called()


def test_a_disabled_model_or_provider_is_unavailable_even_when_the_live_list_has_it(provider_db):
    llama = _provider(provider_db, "llamacpp", "llamacpp", [("m", 1, {})])
    openai = _provider(provider_db, "OpenAI", "openai", [("gpt-x", 1, {})])
    provider_db.update_provider_model(llama["id"], "m", enabled=False)
    provider_db.update_provider(openai["id"], enabled=False)
    with patch("backend.models._live_llamacpp_status", return_value={"m": "loaded"}):
        for model in ("m", "OpenAI/gpt-x"):
            with pytest.raises(ProviderError) as e:
                ensure_model_available(model)
            assert e.value.message == f"The model '{model}' is no longer available: it was removed or disabled. Pick another model and try again."
            assert e.value.retryable is False


def test_disabling_takes_effect_on_the_next_call(provider_db):
    provider = _provider(provider_db, "OpenAI", "openai", [("gpt-x", 1, {})])
    ensure_model_available("OpenAI/gpt-x")
    provider_db.update_provider_model(provider["id"], "gpt-x", enabled=False)
    with patch("backend.models._live_llamacpp_status", return_value={}), pytest.raises(ProviderError):
        ensure_model_available("OpenAI/gpt-x")


def test_a_deleted_registry_model_is_unavailable(provider_db):
    provider = _provider(provider_db, "OpenAI", "openai", [("gpt-x", 1, {})])
    provider_db.delete_provider_model(provider["id"], "gpt-x")
    with patch("backend.models._live_llamacpp_status", return_value={"other": "loaded"}), pytest.raises(ProviderError):
        ensure_model_available("OpenAI/gpt-x")


def test_an_unregistered_id_absent_from_a_readable_live_list_is_unavailable(provider_db):
    with patch("backend.models._live_llamacpp_status", return_value={"other": "loaded"}), pytest.raises(ProviderError):
        ensure_model_available("gone")


def test_a_live_llamacpp_model_missing_from_the_registry_keeps_working(provider_db):
    with patch("backend.models._live_llamacpp_status", return_value={"live-only": "unloaded"}):
        ensure_model_available("live-only")


def test_an_unreadable_live_list_lets_the_turn_through_and_logs_a_warning(provider_db):
    with patch("backend.models._live_llamacpp_status", return_value=None), patch("backend.models.log_event") as events:
        ensure_model_available("whatever")
    assert events.call_args.args[0] == "model_check_live_list_unreadable"


def test_a_long_model_name_is_cut_in_the_sentence(provider_db):
    with patch("backend.models._live_llamacpp_status", return_value={}), pytest.raises(ProviderError) as e:
        ensure_model_available("x" * 300)
    assert "x" * 100 in e.value.message and "x" * 101 not in e.value.message
