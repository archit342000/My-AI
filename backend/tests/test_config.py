import pytest
import os
from unittest.mock import patch, mock_open
import importlib

@pytest.fixture
def clean_env():
    # Clear relevant env vars to ensure clean test state
    vars_to_clear = ["DATA_DIR"]
    old_values = {v: os.environ.get(v) for v in vars_to_clear}
    for v in vars_to_clear:
        if v in os.environ:
            del os.environ[v]
    yield
    # Restore env vars
    for v, val in old_values.items():
        if val is not None:
            os.environ[v] = val

def test_get_secret_env(clean_env):
    from backend.config import get_secret
    with patch.dict(os.environ, {"MY_SECRET": "value123"}):
        assert get_secret("MY_SECRET") == "value123"

def test_get_secret_file(clean_env):
    from backend.config import get_secret
    # Mocking open for /run/secrets/
    with patch("builtins.open", mock_open(read_data="secret_from_file")):
        assert get_secret("MY_FILE_SECRET") == "secret_from_file"

def test_config_paths(clean_env):
    import backend.config
    with patch.dict(os.environ, {"DATA_DIR": "/tmp/my-data"}):
        with patch("os.makedirs"):
            importlib.reload(backend.config)
            assert backend.config.DATA_DIR == "/tmp/my-data"


# --- validate_auth_config ---

def _auth(**over):
    base = {"AUTH_PROVIDER": "cloudflare_access", "ADMIN_EMAIL": "a@x.io",
            "CF_ACCESS_TEAM_DOMAIN": "t.cloudflareaccess.com", "CF_ACCESS_AUD": "aud",
            "AUTH_STATIC_EMAIL": ""}
    base.update(over)
    return patch.multiple("backend.config", **base)


def test_validate_auth_config_cloudflare_ok():
    from backend.config import validate_auth_config
    with _auth():
        validate_auth_config()


def test_validate_auth_config_static_ok():
    from backend.config import validate_auth_config
    with _auth(AUTH_PROVIDER="static", AUTH_STATIC_EMAIL="a@x.io", CF_ACCESS_TEAM_DOMAIN="", CF_ACCESS_AUD=""):
        validate_auth_config()


@pytest.mark.parametrize("over,msg", [
    ({"AUTH_PROVIDER": "basic"}, "AUTH_PROVIDER"),
    ({"ADMIN_EMAIL": ""}, "ADMIN_EMAIL"),
    ({"CF_ACCESS_TEAM_DOMAIN": ""}, "CF_ACCESS_TEAM_DOMAIN"),
    ({"CF_ACCESS_AUD": ""}, "CF_ACCESS_AUD"),
    ({"CF_ACCESS_TEAM_DOMAIN": "https://t.cloudflareaccess.com"}, "bare host"),
    ({"CF_ACCESS_TEAM_DOMAIN": "t.cloudflareaccess.com/path"}, "bare host"),
    ({"CF_ACCESS_TEAM_DOMAIN": "t .cloudflareaccess.com"}, "bare host"),
    ({"CF_ACCESS_TEAM_DOMAIN": "t.cloudflareaccess.com:443"}, "bare host"),
    ({"AUTH_PROVIDER": "static", "AUTH_STATIC_EMAIL": ""}, "AUTH_STATIC_EMAIL"),
])
def test_validate_auth_config_rejects(over, msg):
    from backend.config import validate_auth_config
    with _auth(**over):
        with pytest.raises(ValueError, match=msg):
            validate_auth_config()


def test_team_domain_is_lowercased(clean_env):
    import backend.config
    env = {"CF_ACCESS_TEAM_DOMAIN": " MyTeam.CloudflareAccess.com ", "DATA_DIR": "/tmp/my-data"}
    with patch.dict(os.environ, env):
        with patch("os.makedirs"):
            importlib.reload(backend.config)
            assert backend.config.CF_ACCESS_TEAM_DOMAIN == "myteam.cloudflareaccess.com"
    importlib.reload(backend.config)


def test_empty_static_email_env_falls_back_to_admin_email(clean_env):
    """Compose passes AUTH_STATIC_EMAIL="" when unset; that must still default to ADMIN_EMAIL."""
    import backend.config
    env = {"ADMIN_EMAIL": "admin@x.io", "AUTH_STATIC_EMAIL": "", "DATA_DIR": "/tmp/my-data"}
    with patch.dict(os.environ, env):
        with patch("os.makedirs"):
            importlib.reload(backend.config)
            assert backend.config.AUTH_STATIC_EMAIL == "admin@x.io"
    importlib.reload(backend.config)


def test_auth_emails_are_normalised(clean_env):
    import backend.config
    env = {"ADMIN_EMAIL": "  Admin@X.io ", "DATA_DIR": "/tmp/my-data"}
    with patch.dict(os.environ, env):
        with patch("os.makedirs"):
            importlib.reload(backend.config)
            assert backend.config.ADMIN_EMAIL == "admin@x.io"
            assert backend.config.AUTH_STATIC_EMAIL == "admin@x.io"
    # Restore the module to the real environment so later tests see the original values.
    importlib.reload(backend.config)


def test_rate_limit_settings_have_defaults_and_read_the_environment(clean_env, monkeypatch):
    import backend.config as c
    keys = ("RATE_LIMIT_TURNS_PER_MINUTE", "RATE_LIMIT_SEARCHES_PER_DAY", "RATE_LIMIT_EXEMPT_ADMIN")
    try:
        for key in keys:
            monkeypatch.delenv(key, raising=False)
        importlib.reload(c)
        assert (c.RATE_LIMIT_TURNS_PER_MINUTE, c.RATE_LIMIT_SEARCHES_PER_DAY, c.RATE_LIMIT_EXEMPT_ADMIN) == (10, 200, True)
        monkeypatch.setenv("RATE_LIMIT_TURNS_PER_MINUTE", "3")
        monkeypatch.setenv("RATE_LIMIT_SEARCHES_PER_DAY", "7")
        monkeypatch.setenv("RATE_LIMIT_EXEMPT_ADMIN", "false")
        importlib.reload(c)
        assert (c.RATE_LIMIT_TURNS_PER_MINUTE, c.RATE_LIMIT_SEARCHES_PER_DAY, c.RATE_LIMIT_EXEMPT_ADMIN) == (3, 7, False)
    finally:
        monkeypatch.undo()
        importlib.reload(c)


def _reload_with(monkeypatch, **env):
    import backend.config as c
    for key in ("CODE_RUNNER_MAX_QUEUED_PER_USER", "CODE_RUNNER_QUEUE_TIMEOUT"):
        monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    importlib.reload(c)
    return c


def test_run_queue_settings_have_defaults(clean_env, monkeypatch):
    try:
        c = _reload_with(monkeypatch)
        assert c.CODE_RUNNER_MAX_QUEUED_PER_USER == 2
        assert c.CODE_RUNNER_QUEUE_TIMEOUT == 120
    finally:
        monkeypatch.undo()
        importlib.reload(c)


def test_run_queue_settings_read_the_environment_and_clamp_bad_values(clean_env, monkeypatch):
    import backend.config as c
    try:
        c = _reload_with(monkeypatch, CODE_RUNNER_MAX_QUEUED_PER_USER="5", CODE_RUNNER_QUEUE_TIMEOUT="30")
        assert (c.CODE_RUNNER_MAX_QUEUED_PER_USER, c.CODE_RUNNER_QUEUE_TIMEOUT) == (5, 30)
        c = _reload_with(monkeypatch, CODE_RUNNER_MAX_QUEUED_PER_USER="0", CODE_RUNNER_QUEUE_TIMEOUT="-4")
        assert (c.CODE_RUNNER_MAX_QUEUED_PER_USER, c.CODE_RUNNER_QUEUE_TIMEOUT) == (1, 0)  # never refuses every run
    finally:
        monkeypatch.undo()
        importlib.reload(c)


def test_task_stop_wait_seconds_defaults_to_five_and_reads_the_environment(clean_env, monkeypatch):
    import backend.config as c
    monkeypatch.delenv("TASK_STOP_WAIT_SECONDS", raising=False)
    try:
        c = _reload_with(monkeypatch)
        assert c.TASK_STOP_WAIT_SECONDS == 5.0
        c = _reload_with(monkeypatch, TASK_STOP_WAIT_SECONDS="1.5")
        assert c.TASK_STOP_WAIT_SECONDS == 1.5
    finally:
        monkeypatch.undo()
        importlib.reload(c)


def test_temporary_chat_ttl_defaults_to_a_day_and_reads_the_environment():
    import backend.config
    with patch.dict(os.environ, {}, clear=False):
        os.environ.pop("TEMPORARY_CHAT_TTL_SECONDS", None)
        importlib.reload(backend.config)
        assert backend.config.TEMPORARY_CHAT_TTL_SECONDS == 86400
    with patch.dict(os.environ, {"TEMPORARY_CHAT_TTL_SECONDS": "120"}):
        importlib.reload(backend.config)
        assert backend.config.TEMPORARY_CHAT_TTL_SECONDS == 120
    importlib.reload(backend.config)


# --- device sign-in settings ---

def _device_settings(monkeypatch, **env):
    import backend.config as c
    for key in ("PUBLIC_BASE_URL", "CF_ACCOUNT_ID", "CF_ACCESS_API_TOKEN", "DEVICE_ACCESS_CLAIM",
                "RATE_LIMIT_DEVICE_AUTH_FAILURES_PER_MINUTE", "RATE_LIMIT_DEVICE_ENROLL_PER_MINUTE",
                "DEVICE_SIGNIN_NONCE_TTL_SECONDS", "DEVICE_SIGNIN_MAX_PENDING", "ACCESS_TOKEN_DELETE_RETRY_SECONDS"):
        monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    importlib.reload(c)
    return c


def test_device_settings_defaults(clean_env, monkeypatch):
    import backend.config as c
    try:
        c = _device_settings(monkeypatch)
        assert (c.PUBLIC_BASE_URL, c.CF_ACCOUNT_ID, c.CF_ACCESS_API_TOKEN) == ("", "", "")
        assert c.DEVICE_ACCESS_CLAIM == "common_name"
        assert c.RATE_LIMIT_DEVICE_AUTH_FAILURES_PER_MINUTE == 10
        assert (c.RATE_LIMIT_DEVICE_ENROLL_PER_MINUTE, c.DEVICE_SIGNIN_NONCE_TTL_SECONDS, c.DEVICE_SIGNIN_MAX_PENDING) == (10, 300, 1000)
    finally:
        monkeypatch.undo()
        importlib.reload(c)


def test_access_token_delete_retry_interval_defaults_to_300_and_is_at_least_10(clean_env, monkeypatch):
    import backend.config as c
    try:
        assert _device_settings(monkeypatch).ACCESS_TOKEN_DELETE_RETRY_SECONDS == 300
        assert _device_settings(monkeypatch, ACCESS_TOKEN_DELETE_RETRY_SECONDS="60").ACCESS_TOKEN_DELETE_RETRY_SECONDS == 60
        assert _device_settings(monkeypatch, ACCESS_TOKEN_DELETE_RETRY_SECONDS="0").ACCESS_TOKEN_DELETE_RETRY_SECONDS == 10
        assert _device_settings(monkeypatch, ACCESS_TOKEN_DELETE_RETRY_SECONDS="9").ACCESS_TOKEN_DELETE_RETRY_SECONDS == 10
    finally:
        monkeypatch.undo()
        importlib.reload(c)


def test_device_claim_empty_or_blank_falls_back_to_the_default(clean_env, monkeypatch):
    import backend.config as c
    try:
        assert _device_settings(monkeypatch, DEVICE_ACCESS_CLAIM="").DEVICE_ACCESS_CLAIM == "common_name"
        assert _device_settings(monkeypatch, DEVICE_ACCESS_CLAIM="  ").DEVICE_ACCESS_CLAIM == "common_name"
        assert _device_settings(monkeypatch, DEVICE_ACCESS_CLAIM=" sub ").DEVICE_ACCESS_CLAIM == "sub"
    finally:
        monkeypatch.undo()
        importlib.reload(c)


def test_device_settings_are_read_and_the_base_url_is_normalised(clean_env, monkeypatch):
    import backend.config as c
    try:
        c = _device_settings(monkeypatch, PUBLIC_BASE_URL=" https://my-ai.example.com/ ", CF_ACCOUNT_ID=" " + "AB" * 16 + " ",
                             CF_ACCESS_API_TOKEN=" s3 ", RATE_LIMIT_DEVICE_AUTH_FAILURES_PER_MINUTE="3",
                             RATE_LIMIT_DEVICE_ENROLL_PER_MINUTE="4", DEVICE_SIGNIN_NONCE_TTL_SECONDS="60", DEVICE_SIGNIN_MAX_PENDING="5")
        assert c.PUBLIC_BASE_URL == "https://my-ai.example.com"
        assert c.CF_ACCOUNT_ID == "ab" * 16 and c.CF_ACCESS_API_TOKEN == "s3"
        assert c.RATE_LIMIT_DEVICE_AUTH_FAILURES_PER_MINUTE == 3
        assert (c.RATE_LIMIT_DEVICE_ENROLL_PER_MINUTE, c.DEVICE_SIGNIN_NONCE_TTL_SECONDS, c.DEVICE_SIGNIN_MAX_PENDING) == (4, 60, 5)
    finally:
        monkeypatch.undo()
        importlib.reload(c)


def test_empty_signin_settings_do_not_fail_validation():
    from backend.config import validate_auth_config
    with _auth(PUBLIC_BASE_URL="", CF_ACCOUNT_ID="", CF_ACCESS_API_TOKEN="", DEVICE_ACCESS_CLAIM="common_name"):
        validate_auth_config()


@pytest.mark.parametrize("url", ["https://my-ai.example.com", "https://my-ai.example.com:8443", "http://localhost:5000",
                                 "http://127.0.0.1", "http://[::1]:5000"])
def test_valid_public_base_urls(url):
    from backend.config import validate_auth_config
    with _auth(PUBLIC_BASE_URL=url):
        validate_auth_config()


@pytest.mark.parametrize("url", ["http://my-ai.example.com", "my-ai.example.com", "https://my-ai.example.com/app",
                                 "https://my-ai.example.com?x=1", "https://a b.example.com", "ftp://x.example.com",
                                 "https://", "https://me@my-ai.example.com", "https://my-ai.example.com:port"])
def test_invalid_public_base_urls_name_the_variable(url):
    from backend.config import validate_auth_config
    with _auth(PUBLIC_BASE_URL=url), pytest.raises(ValueError, match="PUBLIC_BASE_URL"):
        validate_auth_config()


def test_a_valid_account_id_and_api_token_pass_validation():
    from backend.config import validate_auth_config
    with _auth(CF_ACCOUNT_ID="0123456789abcdef" * 2, CF_ACCESS_API_TOKEN="tok_ABC-123"):
        validate_auth_config()


@pytest.mark.parametrize("account_id", ["abc", "g" * 32, "0" * 31, "0" * 33, "0123456789abcdef/../" + "0" * 12])
def test_a_malformed_account_id_is_rejected(account_id):
    from backend.config import validate_auth_config
    with _auth(CF_ACCOUNT_ID=account_id), pytest.raises(ValueError, match="CF_ACCOUNT_ID"):
        validate_auth_config()


def test_an_api_token_with_whitespace_is_rejected_without_naming_the_value():
    from backend.config import validate_auth_config
    with _auth(CF_ACCESS_API_TOKEN="secret part"), pytest.raises(ValueError, match="CF_ACCESS_API_TOKEN") as raised:
        validate_auth_config()
    assert "secret" not in str(raised.value).replace("CF_ACCESS_API_TOKEN", "")


@pytest.mark.parametrize("token", ["tok\u00e9n", "tok\x00en", "tok\u200ben"])
def test_an_api_token_that_cannot_be_an_http_header_is_rejected(token):
    from backend.config import validate_auth_config
    with _auth(CF_ACCESS_API_TOKEN=token), pytest.raises(ValueError, match="CF_ACCESS_API_TOKEN"):
        validate_auth_config()


def test_device_claim_with_whitespace_is_rejected():
    from backend.config import validate_auth_config
    with _auth(DEVICE_ACCESS_CLAIM="common name"), pytest.raises(ValueError, match="DEVICE_ACCESS_CLAIM"):
        validate_auth_config()


def test_signin_settings_are_not_needed_with_the_static_provider():
    from backend.config import validate_auth_config
    with _auth(AUTH_PROVIDER="static", AUTH_STATIC_EMAIL="a@x.io", CF_ACCESS_TEAM_DOMAIN="", CF_ACCESS_AUD="",
               PUBLIC_BASE_URL=""):
        validate_auth_config()


# --- sync pull limits ---

def test_sync_pull_limits_default_and_env_override(clean_env, monkeypatch):
    import backend.config as c
    try:
        for key in ("SYNC_PULL_DEFAULT_LIMIT", "SYNC_PULL_MAX_LIMIT"):
            monkeypatch.delenv(key, raising=False)
        importlib.reload(c)
        assert (c.SYNC_PULL_DEFAULT_LIMIT, c.SYNC_PULL_MAX_LIMIT) == (200, 500)
        monkeypatch.setenv("SYNC_PULL_DEFAULT_LIMIT", "50")
        monkeypatch.setenv("SYNC_PULL_MAX_LIMIT", "80")
        importlib.reload(c)
        assert (c.SYNC_PULL_DEFAULT_LIMIT, c.SYNC_PULL_MAX_LIMIT) == (50, 80)
    finally:
        monkeypatch.undo()
        importlib.reload(c)


# --- sync push limits ---

_PUSH_DEFAULTS = {
    "SYNC_PUSH_MAX_BODY_BYTES": 8 * 1024 * 1024, "SYNC_PUSH_MAX_CHATS": 100, "SYNC_PUSH_MAX_MESSAGES": 500,
    "SYNC_PUSH_MAX_ENTITIES": 500, "SYNC_MESSAGE_MAX_BYTES": 1024 * 1024, "SYNC_PUSH_RETENTION_DAYS": 30,
    "SYNC_CLOCK_SKEW_MS": 300000,
}


def test_sync_push_limits_default_and_env_override(clean_env, monkeypatch):
    import backend.config as c
    try:
        for key in _PUSH_DEFAULTS:
            monkeypatch.delenv(key, raising=False)
        importlib.reload(c)
        assert {key: getattr(c, key) for key in _PUSH_DEFAULTS} == _PUSH_DEFAULTS
        monkeypatch.setenv("SYNC_PUSH_MAX_CHATS", "7")
        monkeypatch.setenv("SYNC_PUSH_RETENTION_DAYS", "2")
        importlib.reload(c)
        assert (c.SYNC_PUSH_MAX_CHATS, c.SYNC_PUSH_RETENTION_DAYS) == (7, 2)
    finally:
        monkeypatch.undo()
        importlib.reload(c)


# --- per-user settings and MCP definition limits ---

def test_user_data_limits_default_and_env_override(clean_env, monkeypatch):
    import backend.config as c
    keys = ("USER_SETTING_VALUE_MAX_BYTES", "USER_SETTINGS_MAX", "USER_MCP_SERVERS_MAX")
    try:
        for key in keys:
            monkeypatch.delenv(key, raising=False)
        importlib.reload(c)
        assert (c.USER_SETTING_VALUE_MAX_BYTES, c.USER_SETTINGS_MAX, c.USER_MCP_SERVERS_MAX) == (65536, 500, 50)
        monkeypatch.setenv("USER_SETTING_VALUE_MAX_BYTES", "10")
        monkeypatch.setenv("USER_SETTINGS_MAX", "3")
        monkeypatch.setenv("USER_MCP_SERVERS_MAX", "2")
        importlib.reload(c)
        assert (c.USER_SETTING_VALUE_MAX_BYTES, c.USER_SETTINGS_MAX, c.USER_MCP_SERVERS_MAX) == (10, 3, 2)
    finally:
        monkeypatch.undo()
        importlib.reload(c)


def test_user_content_limits_default_and_env_override(clean_env, monkeypatch):
    import backend.config as c
    keys = ("USER_CONTENT_NAME_MAX_CHARS", "USER_CONTENT_TEXT_MAX_BYTES")
    try:
        for key in keys:
            monkeypatch.delenv(key, raising=False)
        importlib.reload(c)
        assert (c.USER_CONTENT_NAME_MAX_CHARS, c.USER_CONTENT_TEXT_MAX_BYTES) == (200, 262144)
        monkeypatch.setenv("USER_CONTENT_NAME_MAX_CHARS", "5")
        monkeypatch.setenv("USER_CONTENT_TEXT_MAX_BYTES", "10")
        importlib.reload(c)
        assert (c.USER_CONTENT_NAME_MAX_CHARS, c.USER_CONTENT_TEXT_MAX_BYTES) == (5, 10)
    finally:
        monkeypatch.undo()
        importlib.reload(c)
def _reload_config(env):
    import backend.config as cfg
    with patch.dict(os.environ, env):
        return importlib.reload(cfg)


@pytest.fixture
def restore_config():
    yield
    import backend.config as cfg
    importlib.reload(cfg)


def test_sync_blob_max_bytes_default(restore_config):
    env = {k: v for k, v in os.environ.items() if k != "SYNC_BLOB_MAX_BYTES"}
    with patch.dict(os.environ, env, clear=True):
        import backend.config as cfg
        importlib.reload(cfg)
        assert cfg.SYNC_BLOB_MAX_BYTES == 25 * 1024 * 1024


def test_sync_blob_max_bytes_override(restore_config):
    assert _reload_config({"SYNC_BLOB_MAX_BYTES": "1234"}).SYNC_BLOB_MAX_BYTES == 1234


@pytest.mark.parametrize("value", ["0", "-5", "abc", "1.5"])
def test_sync_blob_max_bytes_invalid_raises(restore_config, value):
    with pytest.raises(ValueError):
        _reload_config({"SYNC_BLOB_MAX_BYTES": value})


def test_blob_storage_path_under_data_dir(restore_config, tmp_path):
    cfg = _reload_config({"DATA_DIR": str(tmp_path)})
    assert cfg.BLOB_STORAGE_PATH == os.path.join(str(tmp_path), "blobs")
    assert os.path.isdir(cfg.BLOB_STORAGE_PATH)
def test_provider_key_secret_is_empty_when_unset_and_stripped_when_set(clean_env):
    import backend.config
    try:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PROVIDER_KEY_SECRET", None)
            importlib.reload(backend.config)
            assert backend.config.PROVIDER_KEY_SECRET == ""
        with patch.dict(os.environ, {"PROVIDER_KEY_SECRET": "  " + "s" * 40 + "\n"}):
            importlib.reload(backend.config)
            assert backend.config.PROVIDER_KEY_SECRET == "s" * 40
        assert backend.config.PROVIDER_KEY_SECRET_MIN_LENGTH == 32
    finally:
        importlib.reload(backend.config)


def test_model_list_live_timeout_is_five_seconds():
    import backend.config
    assert backend.config.MODEL_LIST_LIVE_TIMEOUT_SECONDS == 5


def test_provider_url_check_timeout_defaults_to_five_and_reads_the_environment():
    import importlib
    import os
    from unittest.mock import patch
    import backend.config
    try:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PROVIDER_URL_CHECK_TIMEOUT_SECONDS", None)
            importlib.reload(backend.config)
            assert backend.config.PROVIDER_URL_CHECK_TIMEOUT_SECONDS == 5
        with patch.dict(os.environ, {"PROVIDER_URL_CHECK_TIMEOUT_SECONDS": "2.5"}):
            importlib.reload(backend.config)
            assert backend.config.PROVIDER_URL_CHECK_TIMEOUT_SECONDS == 2.5
    finally:
        importlib.reload(backend.config)


def test_anthropic_defaults_have_values_and_read_the_environment():
    import backend.config
    with patch.dict(os.environ, {}, clear=False):
        os.environ.pop("ANTHROPIC_DEFAULT_MAX_TOKENS", None)
        os.environ.pop("ANTHROPIC_DEFAULT_THINKING_BUDGET", None)
        importlib.reload(backend.config)
        assert backend.config.ANTHROPIC_DEFAULT_MAX_TOKENS == 32000
        assert backend.config.ANTHROPIC_DEFAULT_THINKING_BUDGET == 8000
    with patch.dict(os.environ, {"ANTHROPIC_DEFAULT_MAX_TOKENS": "1234", "ANTHROPIC_DEFAULT_THINKING_BUDGET": "2048"}):
        importlib.reload(backend.config)
        assert backend.config.ANTHROPIC_DEFAULT_MAX_TOKENS == 1234
        assert backend.config.ANTHROPIC_DEFAULT_THINKING_BUDGET == 2048
    importlib.reload(backend.config)


def test_provider_probe_constants_have_defaults_and_read_the_environment():
    import backend.config
    names = {"PROVIDER_PROBE_TIMEOUT_SECONDS": (15, "2.5", 2.5), "PROVIDER_PROBE_DEADLINE_SECONDS": (60, "9", 9),
             "PROVIDER_PROBE_MAX_BYTES": (5_000_000, "1000", 1000), "PROVIDER_REFRESH_MAX_PAGES": (10, "3", 3),
             "PROVIDER_REFRESH_MAX_MODELS": (2000, "50", 50)}
    try:
        for name, (default, raw, parsed) in names.items():
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop(name, None)
                importlib.reload(backend.config)
                assert getattr(backend.config, name) == default
            with patch.dict(os.environ, {name: raw}):
                importlib.reload(backend.config)
                assert getattr(backend.config, name) == parsed
    finally:
        importlib.reload(backend.config)


@pytest.fixture
def lazy_embedding():
    """`backend.config` with `EMBEDDING_MODEL` unresolved, restored afterwards."""
    import backend.config as cfg
    saved = cfg.__dict__.pop("EMBEDDING_MODEL", None)
    yield cfg
    cfg.__dict__.pop("EMBEDDING_MODEL", None)
    if saved is not None:
        cfg.EMBEDDING_MODEL = saved


def test_embedding_model_resolves_on_first_read_and_is_cached(lazy_embedding):
    with patch("backend.models.get_embedding_model", return_value="my/embed") as lookup:
        assert lazy_embedding.EMBEDDING_MODEL == "my/embed"
        assert lazy_embedding.EMBEDDING_MODEL == "my/embed"
    assert lookup.call_count == 1
    assert "EMBEDDING_MODEL" in vars(lazy_embedding)


@pytest.mark.parametrize("lookup", [{"return_value": 5}, {"side_effect": RuntimeError("down")}])
def test_embedding_model_falls_back_to_the_default_without_caching_it(lazy_embedding, lookup):
    with patch("backend.models.get_embedding_model", **lookup):
        assert lazy_embedding.EMBEDDING_MODEL == lazy_embedding._DEFAULT_EMBEDDING_MODEL
    assert "EMBEDDING_MODEL" not in vars(lazy_embedding)
    with patch("backend.models.get_embedding_model", return_value="back/up"):
        assert lazy_embedding.EMBEDDING_MODEL == "back/up"


def test_an_unknown_config_attribute_still_raises(lazy_embedding):
    with pytest.raises(AttributeError):
        lazy_embedding.NO_SUCH_SETTING
